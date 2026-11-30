"""
Build an ASSUMED 2018 Annual Operating Plan (AOP) for order volume by region.

Olist did not publish a plan, so this script writes one the way a planning team
might have in December 2017, using ONLY data available before 1 Jan 2018:

  1. Baseline: average weekly orders per customer region over the 11 weeks
     from 2 Oct to 17 Dec 2017, leaving out the Black Friday week (20 Nov),
     which is a one-off spike.
  2. Growth: +2% per month, compounding from January 2018.
  3. Output: one planned order count per Monday week and region for 2018.

The KPI targets (on-time %, delivery days, etc.) live in data/targets.csv.
Both files are inputs to the WBR exactly as a real AOP would be.

Run:  python olist_wbr/data/build_aop_plan.py
"""

from pathlib import Path

import duckdb

HERE = Path(__file__).parent
OLIST = HERE / "olist"
MONTHLY_GROWTH = 0.02
BASELINE_FROM, BASELINE_TO, EXCLUDED_WEEK = "2017-10-02", "2017-12-17", "2017-11-20"


def main() -> None:
    con = duckdb.connect()
    con.execute(f"""
        CREATE TABLE plan AS
        WITH regions(state, region) AS (VALUES
            ('SP','Southeast'),('RJ','Southeast'),('MG','Southeast'),('ES','Southeast'),
            ('PR','South'),('SC','South'),('RS','South'),
            ('DF','Center-West'),('GO','Center-West'),('MT','Center-West'),('MS','Center-West'),
            ('BA','Northeast'),('PE','Northeast'),('CE','Northeast'),('MA','Northeast'),('PB','Northeast'),
            ('RN','Northeast'),('AL','Northeast'),('SE','Northeast'),('PI','Northeast'),
            ('AM','North'),('PA','North'),('RO','North'),('AC','North'),('AP','North'),('RR','North'),('TO','North')
        ),
        weekly AS (
            SELECT DATE_TRUNC('week', o.order_purchase_timestamp)::DATE AS week_start,
                   r.region, COUNT(*) AS orders
            FROM '{OLIST / "orders.parquet"}' o
            JOIN '{OLIST / "customers.parquet"}' c ON c.customer_id = o.customer_id
            JOIN regions r ON r.state = c.customer_state
            WHERE o.order_purchase_timestamp >= DATE '{BASELINE_FROM}'
              AND o.order_purchase_timestamp <  DATE '{BASELINE_TO}' + 1
            GROUP BY 1, 2
        ),
        baseline AS (
            SELECT region, AVG(orders) AS weekly_orders
            FROM weekly
            WHERE week_start <> DATE '{EXCLUDED_WEEK}'
            GROUP BY region
        ),
        weeks AS (
            SELECT CAST(w AS DATE) AS week_start
            FROM generate_series(DATE '2018-01-01', DATE '2018-12-31', INTERVAL 7 DAY) t(w)
        )
        SELECT w.week_start, b.region,
               ROUND(b.weekly_orders * POWER(1 + {MONTHLY_GROWTH}, EXTRACT(month FROM w.week_start)))::INTEGER
                   AS planned_orders
        FROM weeks w CROSS JOIN baseline b
        ORDER BY 1, 2
    """)
    con.execute(f"COPY plan TO '{HERE / 'aop_plan_2018.csv'}' (HEADER)")
    total = con.execute("SELECT SUM(planned_orders) FROM plan").fetchone()[0]
    print(f"Wrote aop_plan_2018.csv: {total:,} planned orders for 2018")


if __name__ == "__main__":
    main()
