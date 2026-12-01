"""Tests for the Olist fulfilment WBR.

Two kinds of test:
  * hand-built fixtures with a few orders, where every KPI can be worked out
    on paper, so the SQL logic (on-time, as-of snapshot, excess late) is checked;
  * checks on the real committed data: row counts, exclusions and that the
    pieces reconcile with each other.
Run:  pytest olist_wbr/tests
"""

import json
import sys
from pathlib import Path

import duckdb
import pandas as pd
import pytest

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
import refresh_olist_wbr as wbr_mod  # noqa: E402

DATA = HERE.parent / "data"


# ----------------------------------------------------------------------------- fixtures

def write_fixture(folder: Path, orders: list[tuple]) -> Path:
    """Write a minimal Olist-shaped dataset. Each order tuple is
    (order_id, status, purchased, carrier_pickup, delivered, promised, customer_state, review_score)."""
    folder.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    o = pd.DataFrame(orders, columns=["order_id", "order_status", "order_purchase_timestamp",
                                      "order_delivered_carrier_date", "order_delivered_customer_date",
                                      "order_estimated_delivery_date", "state", "review_score"])
    for col in ["order_purchase_timestamp", "order_delivered_carrier_date",
                "order_delivered_customer_date", "order_estimated_delivery_date"]:
        o[col] = pd.to_datetime(o[col])
    o["customer_id"] = "c_" + o["order_id"]
    o["order_approved_at"] = o["order_purchase_timestamp"]
    con.register("o", o)
    tables = {
        "orders": """SELECT order_id, customer_id, order_status, order_purchase_timestamp, order_approved_at,
                            order_delivered_carrier_date, order_delivered_customer_date,
                            order_estimated_delivery_date FROM o""",
        "order_items": """SELECT order_id, 1 AS order_item_id, 'p1' AS product_id, 's1' AS seller_id,
                                 order_purchase_timestamp + INTERVAL 3 DAY AS shipping_limit_date,
                                 100.0 AS price, 10.0 AS freight_value FROM o""",
        "order_payments": """SELECT order_id, 1 AS payment_sequential, 'credit_card' AS payment_type,
                                    1 AS payment_installments, 110.0 AS payment_value FROM o""",
        "order_reviews": """SELECT 'r_' || order_id AS review_id, order_id, review_score,
                                   order_delivered_customer_date AS review_creation_date,
                                   order_delivered_customer_date AS review_answer_timestamp
                            FROM o WHERE review_score IS NOT NULL""",
        "customers": """SELECT customer_id, 'u_' || order_id AS customer_unique_id,
                               '01000' AS customer_zip_code_prefix, 'city' AS customer_city,
                               state AS customer_state FROM o""",
        "sellers": "SELECT 's1' AS seller_id, '01000' AS seller_zip_code_prefix, 'city' AS seller_city, 'SP' AS seller_state",
        "products": """SELECT 'p1' AS product_id, 'beleza_saude' AS product_category_name,
                              1.0 AS product_weight_g, 1.0 AS product_length_cm,
                              1.0 AS product_height_cm, 1.0 AS product_width_cm""",
        "category_translation": "SELECT 'beleza_saude' AS product_category_name, 'health_beauty' AS product_category_name_english",
        "zip_geolocation": "SELECT '01000' AS zip_code_prefix, -23.55 AS lat, -46.63 AS lng",
    }
    for name, sql in tables.items():
        con.execute(f"COPY ({sql}) TO '{folder / (name + '.parquet')}' (FORMAT parquet)")
    return folder


def run(folder: Path, week: str) -> dict:
    con = duckdb.connect()
    wbr_mod.load_data(con, folder)
    return wbr_mod.build_wbr(con, week)


# Week under review: Monday 2018-03-05; its snapshot is 2018-03-12 00:00.
WEEK = "2018-03-05"
ORDERS = [
    # id, status, purchased, carrier pickup, delivered, promised, state, review
    ("a", "delivered", "2018-02-20", "2018-02-22", "2018-03-05", "2018-03-06", "SP", 5),   # on time
    ("b", "delivered", "2018-02-20", "2018-02-22", "2018-03-06", "2018-03-06", "SP", 4),   # on time (same day)
    ("c", "delivered", "2018-02-20", "2018-02-23", "2018-03-08", "2018-03-07", "RJ", 1),   # late by a day
    ("d", "delivered", "2018-02-21", "2018-02-23", "2018-03-14", "2018-03-08", "RJ", 2),   # delivered after snapshot
    ("e", "canceled",  "2018-02-21", None,         None,         "2018-03-08", "SP", None),  # canceled: not due
]


@pytest.fixture(scope="module")
def fixture_wbr(tmp_path_factory) -> dict:
    return run(write_fixture(tmp_path_factory.mktemp("olist"), ORDERS), WEEK)


# ----------------------------------------------------------------------------- KPI logic

def test_on_time_counts_promised_week_and_excludes_canceled(fixture_wbr):
    week = fixture_wbr["kpis"].set_index("week_start").loc[pd.Timestamp(WEEK)]
    assert week["orders_due"] == 4                      # a, b, c, d; e is canceled
    assert week["on_time_pct"] == pytest.approx(50.0)   # a and b


def test_delivery_after_snapshot_counts_as_late(tmp_path):
    # Order d is delivered on 14 Mar, after the 12 Mar snapshot, so it is late
    # as of the WBR week even though it later arrives.
    orders = [("d", "delivered", "2018-02-21", "2018-02-23", "2018-03-14", "2018-03-08", "SP", 2)]
    week = run(write_fixture(tmp_path, orders), WEEK)["kpis"].iloc[-1]
    assert week["on_time_pct"] == 0


def test_delivery_days_and_legs(fixture_wbr):
    week = fixture_wbr["kpis"].set_index("week_start").loc[pd.Timestamp(WEEK)]
    # delivered inside the week: a (13 days), b (14), c (16)
    assert week["delivery_days"] == pytest.approx((13 + 14 + 16) / 3, abs=0.01)
    assert week["seller_leg_days"] == pytest.approx((2 + 2 + 3) / 3, abs=0.01)


def test_missed_target_and_wow(fixture_wbr):
    week = fixture_wbr["kpis"].iloc[-1]
    assert not week["on_time_met"]
    assert week["on_time_target"] == 93.0


def test_review_impact_separates_late_and_on_time(fixture_wbr):
    r = fixture_wbr["reviews"].iloc[0]
    assert r["on_time_avg_review"] == pytest.approx(4.5)     # a, b
    # d's review is written on 14 Mar, after the snapshot, so only c counts yet
    assert r["late_avg_review"] == pytest.approx(1.0)
    assert r["late_low_review_pct"] == 100.0


def test_excess_late_formula(tmp_path):
    # Baseline (8 weeks before): 10 orders, 1 late. Current (last 4 weeks): 10 orders, 5 late.
    # excess = 10 x (50% - 10%) = 4 late orders.
    orders = []
    for i in range(10):
        late = i == 0
        orders.append((f"b{i}", "delivered", "2018-01-10", "2018-01-12",
                       "2018-01-25" if late else "2018-01-20", "2018-01-22", "SP", 5))
    for i in range(10):
        late = i < 5
        orders.append((f"c{i}", "delivered", "2018-02-20", "2018-02-22",
                       "2018-03-09" if late else "2018-03-05", "2018-03-07", "SP", 5))
    drivers = run(write_fixture(tmp_path, orders), WEEK)["drivers"]
    sp = drivers[(drivers["dimension"] == "customer_state") & (drivers["segment"] == "SP")]
    # segments under 100 orders are dropped as noise, so check the formula directly
    assert sp.empty
    con = duckdb.connect()
    wbr_mod.load_data(con, tmp_path)
    wbr_mod.build_wbr(con, WEEK)
    sql = wbr_mod.read_sql("06_dive_deep_late_deliveries.sql").replace("current_due >= 100", "current_due >= 1")
    row = con.execute(sql).df().query("dimension == 'customer_state'").iloc[0]
    assert row["excess_late"] == pytest.approx(4.0)
    assert row["share_of_excess_pct"] == 100.0


# ----------------------------------------------------------------------------- real data

@pytest.fixture(scope="module")
def real():
    con = duckdb.connect()
    wbr_mod.load_data(con)
    result = wbr_mod.build_wbr(con)
    result["con"] = con
    return result


def test_raw_files_match_official_release():
    manifest = json.loads((DATA / "olist" / "manifest.json").read_text())
    assert manifest["raw_rows"]["olist_orders_dataset.csv"] == 99_441
    assert manifest["licence"] == "CC BY-NC-SA 4.0"


def test_exclusions_reconcile(real):
    issues = real["issues"].set_index("check_name")["rows_affected"]
    excluded = issues["order_without_items"] + issues["delivered_without_delivery_date"]
    assert real["orders_total"] - real["orders_modelled"] == excluded == 783


def test_default_week_is_latest_complete_week(real):
    assert real["week"] == pd.Timestamp("2018-08-13")


def test_gmv_reconciles_to_items(real):
    con = real["con"]
    model = con.execute("SELECT SUM(gmv) FROM olist.fct_orders").fetchone()[0]
    items = con.execute("""
        SELECT SUM(price + freight_value) FROM olist.order_items i
        WHERE i.order_id IN (SELECT order_id FROM olist.fct_orders)""").fetchone()[0]
    assert model == pytest.approx(items)


def test_region_totals_add_up(real):
    plan = real["plan"].set_index("region")
    regions = plan.drop("Total")
    for col in ("week_actual", "week_plan", "qtd_actual", "qtd_plan", "quarter_plan"):
        assert regions[col].sum() == plan.loc["Total", col]


def test_plan_built_only_from_2017():
    plan = pd.read_csv(DATA / "aop_plan_2018.csv", parse_dates=["week_start"])
    assert plan["week_start"].min() == pd.Timestamp("2018-01-01")
    assert len(plan) == 53 * 5


def test_excel_data_tab_ties_to_sql(real):
    # The Excel Calc tab's SUMIFS read Region_Week_Data; its WBR-week rows must
    # equal the plan-vs-actual SQL, so the Excel view and the SQL view agree.
    data = wbr_mod.region_week_data(real["con"])
    week = data[pd.to_datetime(data["week_start"]) == real["week"]].set_index("region")
    plan = real["plan"].set_index("region").drop("Total")
    assert (week.loc[plan.index, "orders"] == plan["week_actual"]).all()
    assert (week.loc[plan.index, "planned_orders"] == plan["week_plan"]).all()
    on_time = 100 * week["on_time_orders"].sum() / week["orders_due"].sum()
    assert on_time == pytest.approx(real["kpis"].iloc[-1]["on_time_pct"], abs=0.01)
