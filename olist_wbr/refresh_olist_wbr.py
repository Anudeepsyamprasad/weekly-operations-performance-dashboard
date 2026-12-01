"""
Refresh the Olist marketplace fulfilment WBR in one command.

What it does, in order:
  1. Loads the committed Olist Parquet files, the AOP plan, the KPI targets
     and the national-holiday calendar into a DuckDB database.
  2. Runs 15 data-quality checks, then builds a star schema (sql/02).
  3. Picks the WBR week: the latest week whose order volume is complete
     (or the week passed with --week, to replay any past week).
  4. Runs the WBR SQL: weekly KPIs vs target, plan vs actual with a quarter
     forecast, region scorecard, the late-delivery dive deep, the delivery-leg
     breakdown and the review impact.
  5. Applies the alert rules and writes the outputs to outputs/<week>/:
       WBR_<week>.xlsx  - one tab per section, plus a live-formula Excel tab
       WBR_summary.md   - the written callouts
       alerts.csv       - rules that fired this week
       charts/*.png
     and, for the latest week, Tableau-ready extracts in outputs/tableau/.

The SQL is PostgreSQL syntax; DuckDB runs it locally on the Parquet files.

Run:  python olist_wbr/refresh_olist_wbr.py                 # latest complete week
      python olist_wbr/refresh_olist_wbr.py --week 2018-03-26
"""

import argparse
import os
import re
from pathlib import Path

import duckdb
import matplotlib
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from openpyxl import load_workbook  # noqa: E402
from openpyxl.formatting.rule import CellIsRule  # noqa: E402
from openpyxl.styles import Font, PatternFill  # noqa: E402

HERE = Path(__file__).parent
DATA = HERE / "data"
SQL = HERE / "sql"
OUT = HERE / "outputs"

LINE_COLOR = "#2a6fdb"
PLAN_COLOR = "#8a8f98"
ALERT_COLOR = "#d93025"
TEXT_COLOR = "#3c4043"
PNG_META = {"Software": None}   # keeps chart files byte-identical between runs

# Alert thresholds (see docs/alerts.md)
ALERT_CONSECUTIVE_MISSES = 2       # a KPI missed target this many weeks in a row
ALERT_WOW_DROP_PP = 3.0            # on-time fell this many points in one week
ALERT_SEGMENT_SHARE_PCT = 40.0     # one segment explains this share of excess late orders...
ALERT_SEGMENT_MIN_EXCESS = 50      # ...and at least this many excess late orders
ALERT_EXCLUDED_ROWS_PCT = 1.0      # data-quality exclusions above this share of orders


def read_sql(name: str) -> str:
    return (SQL / name).read_text()


def load_data(con: duckdb.DuckDBPyConnection, olist_dir: Path = DATA / "olist") -> None:
    con.execute("CREATE SCHEMA IF NOT EXISTS olist")
    for path in sorted(olist_dir.glob("*.parquet")):
        con.execute(f"CREATE OR REPLACE TABLE olist.{path.stem} AS SELECT * FROM read_parquet('{path}')")
    con.execute(f"CREATE OR REPLACE TABLE olist.targets AS SELECT * FROM read_csv('{DATA / 'targets.csv'}', header = true)")
    con.execute(f"CREATE OR REPLACE TABLE olist.aop_plan AS SELECT * FROM read_csv('{DATA / 'aop_plan_2018.csv'}', header = true)")
    con.execute(f"CREATE OR REPLACE TABLE olist.br_holidays AS SELECT * FROM read_csv('{DATA / 'br_national_holidays.csv'}', header = true)")


def latest_complete_week(con: duckdb.DuckDBPyConnection) -> pd.Timestamp:
    """Latest week whose orders reach 70% of the previous 4 weeks' average.
    The public extract tails off in late Aug 2018, so the last weeks are partial."""
    weeks = con.execute("""
        WITH w AS (SELECT purchase_week, COUNT(*) AS orders FROM olist.fct_orders GROUP BY 1)
        SELECT purchase_week, orders,
               AVG(orders) OVER (ORDER BY purchase_week ROWS BETWEEN 4 PRECEDING AND 1 PRECEDING) AS prior_avg
        FROM w ORDER BY purchase_week
    """).df()
    weeks["complete"] = weeks["orders"] >= 0.7 * weeks["prior_avg"].fillna(0)
    busy = weeks[weeks["orders"] >= 500]
    last_busy = busy["purchase_week"].max()
    complete = weeks[(weeks["purchase_week"] <= last_busy) & weeks["complete"]]
    return pd.Timestamp(complete["purchase_week"].max())


def build_wbr(con: duckdb.DuckDBPyConnection, week: str | None = None) -> dict:
    """Run every WBR query for one week and return the results as DataFrames."""
    issues = con.execute(read_sql("01_data_quality_checks.sql")).df()
    con.execute(read_sql("02_build_model.sql"))
    wbr_week = pd.Timestamp(week) if week else latest_complete_week(con)
    if wbr_week.dayofweek != 0:
        raise ValueError(f"--week must be a Monday, got {wbr_week.date()}")
    con.execute(f"CREATE OR REPLACE TABLE olist.wbr_params AS SELECT DATE '{wbr_week.date()}' AS week_start")
    return {
        "week": wbr_week,
        "issues": issues,
        "kpis": con.execute(read_sql("03_wbr_weekly_kpis.sql")).df(),
        "plan": con.execute(read_sql("04_plan_vs_actual.sql")).df(),
        "regions": con.execute(read_sql("05_region_scorecard.sql")).df(),
        "drivers": con.execute(read_sql("06_dive_deep_late_deliveries.sql")).df(),
        "legs": con.execute(read_sql("07_delivery_leg_breakdown.sql")).df(),
        "reviews": con.execute(read_sql("08_review_impact.sql")).df(),
        "orders_total": con.execute("SELECT COUNT(*) FROM olist.orders").fetchone()[0],
        "orders_modelled": con.execute("SELECT COUNT(*) FROM olist.fct_orders").fetchone()[0],
    }


# --------------------------------------------------------------------------- analysis

def leg_driver(legs: pd.DataFrame) -> tuple[str, str]:
    """Which part of the delivery explains the change in lateness, and what to do next."""
    change = legs.set_index("metric")["change"]
    pressure = {
        "carrier": change["carrier_leg_days"],
        "seller": change["seller_leg_days"],
        "promise": -change["promised_days"],        # a shorter promise adds pressure
    }
    cause = max(pressure, key=pressure.get)
    if cause == "carrier":
        text = (f"the carrier leg grew {change['carrier_leg_days']:+.1f} days while the seller leg "
                f"moved {change['seller_leg_days']:+.1f} and the promise {change['promised_days']:+.1f}")
        action = "Escalate carrier transit times with the logistics partner for the states listed above."
    elif cause == "seller":
        text = (f"sellers took {change['seller_leg_days']:+.1f} days longer to hand orders to the carrier "
                f"while the carrier leg moved {change['carrier_leg_days']:+.1f}")
        action = "Contact the sellers missing their dispatch deadline in the states listed above."
    else:
        text = (f"the promised delivery window was cut by {-change['promised_days']:.1f} days while the "
                f"carrier leg moved {change['carrier_leg_days']:+.1f} and the seller leg "
                f"{change['seller_leg_days']:+.1f}")
        action = "Review the promise-date change for the segments listed above and restore buffer where they now miss."
    return text, action


def top_segment(drivers: pd.DataFrame, dimension: str) -> pd.Series | None:
    rows = drivers[(drivers["dimension"] == dimension) & (drivers["excess_late"] > 0)]
    if not len(rows):
        return None
    seg = rows.iloc[0].copy()
    seg["segment"] = re.sub(r"^\d\. ", "", str(seg["segment"]))   # "1. <250 km" -> "<250 km"
    return seg


def find_alerts(wbr: dict) -> pd.DataFrame:
    kpis, alerts = wbr["kpis"], []
    checks = [("on_time_met", "On-time delivery %", "on_time_pct", "on_time_target"),
              ("delivery_days_met", "Delivery days", "delivery_days", "delivery_days_target"),
              ("dispatch_met", "Seller dispatch on-time %", "dispatch_on_time_pct", "dispatch_target"),
              ("low_review_met", "1-2 star review %", "low_review_pct", "low_review_target"),
              ("cancel_met", "Cancel %", "cancel_pct", "cancel_target")]
    latest = kpis.iloc[-1]
    for flag, label, col, target in checks:
        streak = 0
        for met in kpis[flag].iloc[::-1]:
            if met is False or met == 0:
                streak += 1
            else:
                break
        if streak >= ALERT_CONSECUTIVE_MISSES:
            weeks = f"{streak}+" if streak == len(kpis) else str(streak)   # the table holds 13 weeks
            alerts.append(("target_miss_streak", "high",
                           f"{label} missed target {weeks} weeks running "
                           f"({latest[col]:.2f} vs {latest[target]:.2f})."))
    if pd.notna(latest["on_time_wow_pp"]) and latest["on_time_wow_pp"] <= -ALERT_WOW_DROP_PP:
        alerts.append(("on_time_wow_drop", "high",
                       f"On-time delivery fell {latest['on_time_wow_pp']:.2f} pp week over week."))
    for dim in ("customer_state", "seller_state", "distance_band", "category"):
        seg = top_segment(wbr["drivers"], dim)
        if seg is not None and seg["share_of_excess_pct"] >= ALERT_SEGMENT_SHARE_PCT \
                and seg["excess_late"] >= ALERT_SEGMENT_MIN_EXCESS:
            alerts.append(("concentrated_late_deliveries", "medium",
                           f"{dim.replace('_', ' ').capitalize()} {seg['segment']} explains "
                           f"{seg['share_of_excess_pct']:.0f}% of excess late orders "
                           f"({seg['excess_late']:.0f} orders)."))
    excluded = wbr["orders_total"] - wbr["orders_modelled"]
    if 100 * excluded / wbr["orders_total"] > ALERT_EXCLUDED_ROWS_PCT:
        alerts.append(("data_quality_exclusions", "medium",
                       f"{excluded:,} of {wbr['orders_total']:,} orders excluded by data-quality checks."))
    return pd.DataFrame(alerts, columns=["rule", "severity", "message"])


def write_callouts(wbr: dict, alerts: pd.DataFrame, is_latest: bool) -> list[str]:
    k = wbr["kpis"].iloc[-1]
    week = wbr["week"].strftime("%d %b %Y")
    label = "latest complete week" if is_latest else "replayed week"
    lines = [f"**Week of {week}** ({label}; all figures as of the end of that week)", ""]

    total = wbr["plan"][wbr["plan"]["region"] == "Total"].iloc[0]
    lines.append(
        f"- **Volume:** {k['orders']:,.0f} orders ({k['orders_wow_pct']:+.1f}% WoW), "
        f"{total['week_vs_plan_pct']:+.1f}% vs AOP plan. Quarter to date {total['qtd_vs_plan_pct']:+.1f}% vs plan; "
        f"run-rate forecast for the quarter {total['quarter_forecast']:,.0f} orders "
        f"({total['forecast_vs_plan_pct']:+.1f}% vs plan).")
    met = "met" if k["on_time_met"] else "missed"
    lines.append(
        f"- **On-time delivery:** {k['on_time_pct']:.2f}% ({k['on_time_wow_pp']:+.2f} pp WoW), {met} the "
        f"{k['on_time_target']:.0f}% target (4-week average {k['on_time_4wk_avg']:.2f}%).")
    lines.append(
        f"- **Speed and dispatch:** {k['delivery_days']:.1f} delivery days (target {k['delivery_days_target']:.0f}); "
        f"sellers handed {k['dispatch_on_time_pct']:.1f}% of items to the carrier by their deadline "
        f"(target {k['dispatch_target']:.0f}%).")
    lines.append(
        f"- **Customer:** {k['low_review_pct']:.1f}% of reviews were 1-2 stars "
        f"(target {k['low_review_target']:.0f}%); open backlog {k['open_backlog']:,.0f} orders.")

    legs = wbr["legs"].set_index("metric")
    late_b, late_c = legs.loc["late_pct", "baseline"], legs.loc["late_pct", "current"]
    if late_c > late_b:
        cause, action = leg_driver(wbr["legs"])
        lines.append(
            f"- **Dive deep:** late deliveries rose from {late_b:.1f}% to {late_c:.1f}% "
            f"(last 4 promised weeks vs the 8 before) because {cause}.")
        parts = []
        for dim, name in (("customer_state", "customer state"), ("seller_state", "seller state"),
                          ("distance_band", "distance")):
            seg = top_segment(wbr["drivers"], dim)
            if seg is not None:
                parts.append(f"{name} {seg['segment']} ({seg['share_of_excess_pct']:.0f}% of excess, "
                             f"late rate {seg['baseline_late_pct']:.1f}% -> {seg['current_late_pct']:.1f}%)")
        if parts:
            lines.append("  Biggest contributors: " + "; ".join(parts) + ".")
        lines.append(f"  **Next step:** {action}")
    else:
        lines.append(f"- **Dive deep:** late deliveries fell from {late_b:.1f}% to {late_c:.1f}% "
                     f"(last 4 promised weeks vs the 8 before); no driver to chase.")

    r = wbr["reviews"].iloc[0]
    lines.append(
        f"- **Why it matters:** late orders get a 1-2 star review {r['late_low_review_pct']:.0f}% of the time vs "
        f"{r['on_time_low_review_pct']:.0f}% when on time ({r['low_review_multiple']:.1f}x). "
        f"This period's {max(r['current_excess_late'], 0):,.0f} net excess late orders mean about "
        f"{r['extra_low_reviews_expected']:,.0f} extra 1-2 star reviews.")

    issues = wbr["issues"]
    failed = issues[issues["rows_affected"] > 0]
    excluded = wbr["orders_total"] - wbr["orders_modelled"]
    lines.append(
        f"- **Data quality:** {len(failed)} of {len(issues)} checks found issues; {excluded:,} of "
        f"{wbr['orders_total']:,} orders excluded, the rest corrected or flagged (see the Data Quality tab).")
    if len(alerts):
        lines.append(f"- **Alerts ({len(alerts)}):** " + " ".join(alerts["message"]))
    return lines


# --------------------------------------------------------------------------- charts

def _style(ax, title: str) -> None:
    ax.set_title(title, loc="left", fontsize=11, color=TEXT_COLOR)
    ax.grid(axis="y", color="#e6e6e6", linewidth=0.8)
    ax.set_axisbelow(True)
    ax.spines[["top", "right"]].set_visible(False)
    ax.tick_params(colors=TEXT_COLOR, labelsize=8)


def draw_kpi_chart(kpis: pd.DataFrame, col: str, target_col: str, title: str, unit: str, path: Path) -> None:
    fig, ax = plt.subplots(figsize=(8, 3.2), dpi=150)
    weeks = pd.to_datetime(kpis["week_start"])
    ax.plot(weeks, kpis[col], color=LINE_COLOR, linewidth=2, marker="o", markersize=4)
    target = kpis[target_col].iloc[0]
    ax.axhline(target, color=PLAN_COLOR, linewidth=1.2, linestyle="--")
    ax.text(weeks.iloc[0], target, "  target", va="bottom", color=PLAN_COLOR, fontsize=8)
    ax.annotate(f"{kpis[col].iloc[-1]:.1f}{unit}", (weeks.iloc[-1], kpis[col].iloc[-1]),
                textcoords="offset points", xytext=(6, 0), va="center", fontsize=9, color=TEXT_COLOR)
    _style(ax, title)
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(path, metadata=PNG_META)
    plt.close(fig)


def draw_plan_chart(con: duckdb.DuckDBPyConnection, path: Path) -> None:
    data = con.execute("""
        WITH p AS (SELECT week_start, SUM(planned_orders) AS plan FROM olist.aop_plan GROUP BY 1),
             a AS (SELECT purchase_week AS week_start, COUNT(*) AS actual FROM olist.fct_orders GROUP BY 1)
        SELECT p.week_start, p.plan, a.actual
        FROM p JOIN a USING (week_start), olist.wbr_params w
        WHERE p.week_start > w.week_start - INTERVAL '13 weeks' AND p.week_start <= w.week_start
        ORDER BY 1
    """).df()
    fig, ax = plt.subplots(figsize=(8, 3.2), dpi=150)
    weeks = pd.to_datetime(data["week_start"])
    ax.plot(weeks, data["actual"], color=LINE_COLOR, linewidth=2, marker="o", markersize=4, label="Actual")
    ax.plot(weeks, data["plan"], color=PLAN_COLOR, linewidth=1.2, linestyle="--", label="AOP plan")
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    _style(ax, "Weekly orders: actual vs AOP plan")
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(path, metadata=PNG_META)
    plt.close(fig)


def draw_leg_chart(legs: pd.DataFrame, path: Path) -> None:
    rows = legs.set_index("metric").loc[["promised_days", "seller_leg_days", "carrier_leg_days"]]
    labels = ["Promise window", "Seller leg", "Carrier leg"]
    fig, ax = plt.subplots(figsize=(8, 2.8), dpi=150)
    colors = [ALERT_COLOR if (m == "promised_days" and v < 0) or (m != "promised_days" and v > 0)
              else PLAN_COLOR for m, v in zip(rows.index, rows["change"])]
    ax.barh(labels[::-1], rows["change"].iloc[::-1], color=colors[::-1], height=0.55)
    ax.axvline(0, color=TEXT_COLOR, linewidth=0.8)
    for y, v in enumerate(rows["change"].iloc[::-1]):
        ax.text(v, y, f" {v:+.1f} d ", va="center", ha="left" if v >= 0 else "right", fontsize=8, color=TEXT_COLOR)
    _style(ax, "Change in days: last 4 weeks vs the 8 before (red = adds lateness)")
    ax.grid(axis="x", color="#e6e6e6", linewidth=0.8)
    ax.margins(x=0.15)   # room for the value labels
    fig.tight_layout()
    fig.savefig(path, metadata=PNG_META)
    plt.close(fig)


def draw_driver_chart(drivers: pd.DataFrame, path: Path) -> None:
    top = drivers[drivers["dimension"] == "customer_state"].head(8).iloc[::-1]
    fig, ax = plt.subplots(figsize=(8, 3.4), dpi=150)
    ax.barh(top["segment"], top["excess_late"], color=LINE_COLOR, height=0.6)
    ax.axvline(0, color=TEXT_COLOR, linewidth=0.8)
    for y, v in enumerate(top["excess_late"]):
        ax.text(v, y, f" {v:+.0f} ", va="center", ha="left" if v >= 0 else "right", fontsize=8, color=TEXT_COLOR)
    _style(ax, "Excess late orders by customer state (last 4 weeks vs the 8 before)")
    ax.grid(axis="x", color="#e6e6e6", linewidth=0.8)
    ax.margins(x=0.15)   # room for the value labels
    fig.tight_layout()
    fig.savefig(path, metadata=PNG_META)
    plt.close(fig)


# --------------------------------------------------------------------------- Excel

def region_week_data(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Raw region x week rows for the formula tab, 13 weeks ending at the WBR week."""
    return con.execute("""
        WITH w AS (SELECT week_start AS wbr_week, CAST(week_start + INTERVAL '7 days' AS TIMESTAMP) AS snap
                   FROM olist.wbr_params),
        placed AS (SELECT purchase_week AS week_start, customer_region AS region, COUNT(*) AS orders
                   FROM olist.fct_orders GROUP BY 1, 2),
        due AS (SELECT promised_week AS week_start, customer_region AS region, COUNT(*) AS orders_due,
                       SUM(CASE WHEN delivered_at < w.snap AND delivered_on_time THEN 1 ELSE 0 END) AS on_time_orders
                FROM olist.fct_orders, w WHERE NOT is_canceled GROUP BY 1, 2)
        SELECT p.week_start, p.region, COALESCE(a.orders, 0) AS orders, p.planned_orders,
               COALESCE(d.orders_due, 0) AS orders_due, COALESCE(d.on_time_orders, 0) AS on_time_orders
        FROM olist.aop_plan p
        CROSS JOIN w
        LEFT JOIN placed a ON a.week_start = p.week_start AND a.region = p.region
        LEFT JOIN due d    ON d.week_start = p.week_start AND d.region = p.region
        WHERE p.week_start > w.wbr_week - INTERVAL '13 weeks' AND p.week_start <= w.wbr_week
        ORDER BY 1, 2
    """).df()


def add_formula_tab(path: Path, data: pd.DataFrame, week: pd.Timestamp) -> None:
    """A tab that recomputes the region view with live Excel formulas
    (SUMIFS, INDEX/MATCH, XLOOKUP, IFERROR, SUMPRODUCT) and conditional formatting, so the
    numbers can be checked and extended in Excel without Python."""
    wb = load_workbook(path)
    ws = wb.create_sheet("Excel Calc", 1)
    ws["A1"] = "Region view rebuilt with Excel formulas from the Region_Week_Data tab"
    ws["A1"].font = Font(bold=True, size=12)
    ws["A2"] = "WBR week (change to recalculate):"
    ws["C2"] = week.to_pydatetime()
    ws["C2"].number_format = "yyyy-mm-dd"
    ws["A3"] = "On-time target (INDEX/MATCH from Targets tab):"
    ws["C3"] = '=INDEX(Targets!B:B,MATCH("on_time_pct",Targets!A:A,0))/100'
    ws["C3"].number_format = "0.0%"
    ws["E3"] = "Same lookup with XLOOKUP (Excel 365):"
    ws["H3"] = '=_xlfn.XLOOKUP("on_time_pct",Targets!A:A,Targets!B:B)/100'
    ws["H3"].number_format = "0.0%"

    headers = ["Region", "Orders (week)", "Plan (week)", "vs plan", "Orders due", "On time",
               "On-time %", "vs target", "Status", "13-wk on-time %"]
    for i, h in enumerate(headers, start=1):
        ws.cell(row=5, column=i, value=h).font = Font(bold=True)
    d = "Region_Week_Data"
    regions = ["Southeast", "South", "Northeast", "Center-West", "North"]
    for r, region in enumerate(regions + ["Total"], start=6):
        ws.cell(row=r, column=1, value=region)
        if region == "Total":
            for col in "BCEF":
                ws[f"{col}{r}"] = f"=SUM({col}6:{col}{r - 1})"
            ws[f"J{r}"] = f"=IFERROR(SUM({d}!F:F)/SUM({d}!E:E),\"\")"
        else:
            ws[f"B{r}"] = f"=SUMIFS({d}!C:C,{d}!B:B,$A{r},{d}!A:A,$C$2)"
            ws[f"C{r}"] = f"=SUMIFS({d}!D:D,{d}!B:B,$A{r},{d}!A:A,$C$2)"
            ws[f"E{r}"] = f"=SUMIFS({d}!E:E,{d}!B:B,$A{r},{d}!A:A,$C$2)"
            ws[f"F{r}"] = f"=SUMIFS({d}!F:F,{d}!B:B,$A{r},{d}!A:A,$C$2)"
            ws[f"J{r}"] = (f"=IFERROR(SUMPRODUCT(({d}!B2:B200=$A{r})*{d}!F2:F200)"
                           f"/SUMPRODUCT(({d}!B2:B200=$A{r})*{d}!E2:E200),\"\")")
        ws[f"D{r}"] = f"=IFERROR(B{r}/C{r}-1,\"\")"
        ws[f"G{r}"] = f"=IFERROR(F{r}/E{r},\"\")"
        ws[f"H{r}"] = f"=IFERROR(G{r}-$C$3,\"\")"
        ws[f"I{r}"] = f"=IF(G{r}=\"\",\"\",IF(G{r}>=$C$3,\"Met\",\"Missed\"))"
        for col in "DGHJ":
            ws[f"{col}{r}"].number_format = "0.0%"
    red, green = PatternFill("solid", fgColor="F8D7DA"), PatternFill("solid", fgColor="D4EDDA")
    ws.conditional_formatting.add("I6:I11", CellIsRule(operator="equal", formula=['"Missed"'], fill=red))
    ws.conditional_formatting.add("I6:I11", CellIsRule(operator="equal", formula=['"Met"'], fill=green))
    ws.conditional_formatting.add("D6:D11", CellIsRule(operator="lessThan", formula=["0"], fill=red))
    ws["A13"] = ("Pivot practice: select Region_Week_Data, Insert > PivotTable, Rows = region, "
                 "Columns = week_start, Values = Sum of orders and Sum of planned_orders.")
    ws["A13"].font = Font(italic=True, color="666666")
    for col, width in zip("ABCDEFGHIJ", [16, 14, 12, 10, 12, 10, 11, 10, 10, 15]):
        ws.column_dimensions[col].width = width
    wb.save(path)


# --------------------------------------------------------------------------- outputs

def write_outputs(con: duckdb.DuckDBPyConnection, wbr: dict, callouts: list[str],
                  alerts: pd.DataFrame, is_latest: bool) -> Path:
    week = wbr["week"].strftime("%Y-%m-%d")
    folder = OUT / week
    charts = folder / "charts"
    charts.mkdir(parents=True, exist_ok=True)

    sections = {
        "Weekly KPIs": wbr["kpis"],
        "Plan vs Actual": wbr["plan"],
        "Regions": wbr["regions"],
        "Dive Deep - Late": wbr["drivers"],
        "Delivery Legs": wbr["legs"],
        "Review Impact": wbr["reviews"],
        "Alerts": alerts,
        "Data Quality": wbr["issues"],
    }
    excel_path = folder / f"WBR_{week}.xlsx"
    with pd.ExcelWriter(excel_path) as xl:
        pd.DataFrame({"WBR callouts": [c.replace("**", "").strip() for c in callouts if c]}).to_excel(
            xl, sheet_name="Summary", index=False)
        for name, df in sections.items():
            df.to_excel(xl, sheet_name=name, index=False)
        region_week_data(con).to_excel(xl, sheet_name="Region_Week_Data", index=False)
        pd.read_csv(DATA / "targets.csv").to_excel(xl, sheet_name="Targets", index=False)
    add_formula_tab(excel_path, region_week_data(con), wbr["week"])

    kpis = wbr["kpis"]
    draw_kpi_chart(kpis, "on_time_pct", "on_time_target", "On-time delivery % vs target", "%",
                   charts / "on_time_trend.png")
    draw_kpi_chart(kpis, "low_review_pct", "low_review_target", "1-2 star reviews % vs target", "%",
                   charts / "low_review_trend.png")
    draw_plan_chart(con, charts / "orders_vs_plan.png")
    draw_leg_chart(wbr["legs"], charts / "delivery_legs.png")
    draw_driver_chart(wbr["drivers"], charts / "late_drivers_by_state.png")

    alerts.to_csv(folder / "alerts.csv", index=False)
    summary = ["# Olist fulfilment WBR", ""] + callouts + [
        "", "![Orders vs plan](charts/orders_vs_plan.png)",
        "", "![On-time](charts/on_time_trend.png)",
        "", "![Delivery legs](charts/delivery_legs.png)",
        "", "![Late drivers](charts/late_drivers_by_state.png)",
        "", "![1-2 star reviews](charts/low_review_trend.png)",
        "", "_Real public data: Olist Brazilian E-Commerce Public Dataset (CC BY-NC-SA 4.0). "
            "The AOP plan and targets are assumptions. Generated by `refresh_olist_wbr.py`._", ""]
    (folder / "WBR_summary.md").write_text("\n".join(summary))

    if is_latest:
        write_tableau_extracts(con)
    return excel_path


def write_tableau_extracts(con: duckdb.DuckDBPyConnection) -> None:
    """Flat files for Tableau Public (it cannot read Parquet): one row per order,
    plus weekly region KPIs with the plan, and the targets."""
    folder = OUT / "tableau"
    folder.mkdir(parents=True, exist_ok=True)
    con.execute(f"""
        COPY (
            SELECT order_id, order_status, is_canceled,
                   CAST(purchased_at AS DATE) AS purchase_date, purchase_week,
                   CAST(promised_date AS DATE) AS promised_date, promised_week,
                   CAST(delivered_at AS DATE) AS delivered_date, delivered_week,
                   customer_state, customer_region, seller_state, seller_region, category,
                   items, ROUND(gmv, 2) AS gmv_brl, ROUND(freight_value, 2) AS freight_brl,
                   ROUND(promised_days, 2) AS promised_days, ROUND(seller_leg_days, 2) AS seller_leg_days,
                   ROUND(carrier_leg_days, 2) AS carrier_leg_days, ROUND(delivery_days, 2) AS delivery_days,
                   delivered_on_time, distance_km, review_score,
                   CAST(review_creation_date AS DATE) AS review_date
            FROM olist.fct_orders
            ORDER BY purchased_at
        ) TO '{folder / "olist_orders.csv"}' (HEADER)
    """)
    con.execute(f"""
        COPY (
            WITH placed AS (SELECT purchase_week AS week_start, customer_region AS region, COUNT(*) AS orders,
                                   ROUND(SUM(gmv), 2) AS gmv_brl
                            FROM olist.fct_orders GROUP BY 1, 2),
                 due AS (SELECT promised_week AS week_start, customer_region AS region, COUNT(*) AS orders_due,
                                SUM(CASE WHEN delivered_on_time THEN 1 ELSE 0 END) AS on_time_orders
                         FROM olist.fct_orders WHERE NOT is_canceled GROUP BY 1, 2)
            SELECT COALESCE(a.week_start, p.week_start) AS week_start,
                   COALESCE(a.region, p.region) AS region,
                   a.orders, a.gmv_brl, p.planned_orders, d.orders_due, d.on_time_orders
            FROM placed a
            FULL OUTER JOIN olist.aop_plan p ON p.week_start = a.week_start AND p.region = a.region
            LEFT JOIN due d ON d.week_start = COALESCE(a.week_start, p.week_start)
                           AND d.region = COALESCE(a.region, p.region)
            WHERE COALESCE(a.week_start, p.week_start) BETWEEN DATE '2017-01-02' AND DATE '2018-08-27'
            ORDER BY 1, 2
        ) TO '{folder / "weekly_region_kpis.csv"}' (HEADER)
    """)
    pd.read_csv(DATA / "targets.csv").to_csv(folder / "targets.csv", index=False)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--week", help="Monday of the week to report (YYYY-MM-DD). Default: latest complete week.")
    args = parser.parse_args()

    con = duckdb.connect()
    load_data(con)
    wbr = build_wbr(con, args.week)
    is_latest = wbr["week"] == latest_complete_week(con)
    alerts = find_alerts(wbr)
    callouts = write_callouts(wbr, alerts, is_latest)
    excel_path = write_outputs(con, wbr, callouts, alerts, is_latest)
    print("\n".join(callouts))
    print(f"\nWBR written to {excel_path.relative_to(HERE.parent)}")

    # In GitHub Actions, show the callouts and alerts on the run's summary page.
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a") as f:
            f.write("## Olist fulfilment WBR\n\n" + "\n".join(callouts) + "\n")


if __name__ == "__main__":
    main()
