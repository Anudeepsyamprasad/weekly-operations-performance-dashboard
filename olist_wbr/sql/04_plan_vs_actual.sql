-- Step 4: actual orders vs the AOP plan, by region, for the quarter that
-- contains the WBR week. Shows the WBR week, quarter-to-date (QTD), and a
-- run-rate forecast for the full quarter:
--   forecast = QTD actual + (average of the last 4 weeks) x (weeks left)
-- The plan is an assumed AOP built from 2017 data only (data/build_aop_plan.py).

WITH params AS (
    SELECT week_start AS wbr_week,
           CAST(DATE_TRUNC('quarter', week_start) AS DATE) AS quarter_start,
           CAST(DATE_TRUNC('quarter', week_start) + INTERVAL '3 months' AS DATE) AS quarter_end
    FROM olist.wbr_params
),
plan AS (   -- plan weeks that START inside the quarter
    SELECT a.region, a.week_start, a.planned_orders
    FROM olist.aop_plan a
    CROSS JOIN params p
    WHERE a.week_start >= p.quarter_start AND a.week_start < p.quarter_end
),
actual AS (
    SELECT f.customer_region AS region, f.purchase_week AS week_start, COUNT(*) AS orders
    FROM olist.fct_orders f
    CROSS JOIN params p
    WHERE f.purchase_week >= p.quarter_start AND f.purchase_week <= p.wbr_week
      AND f.customer_region IS NOT NULL
    GROUP BY 1, 2
),
weekly AS (
    SELECT pl.region, pl.week_start, pl.planned_orders,
           COALESCE(a.orders, 0) AS actual_orders,
           pl.week_start <= p.wbr_week AS is_elapsed
    FROM plan pl
    CROSS JOIN params p
    LEFT JOIN actual a ON a.region = pl.region AND a.week_start = pl.week_start
),
last4 AS (
    SELECT w.region, AVG(w.actual_orders) AS run_rate
    FROM weekly w CROSS JOIN params p
    WHERE w.is_elapsed AND w.week_start > p.wbr_week - INTERVAL '4 weeks'
    GROUP BY w.region
),
by_region AS (
    SELECT w.region,
           SUM(CASE WHEN w.week_start = p.wbr_week THEN w.actual_orders  END) AS week_actual,
           SUM(CASE WHEN w.week_start = p.wbr_week THEN w.planned_orders END) AS week_plan,
           SUM(CASE WHEN w.is_elapsed THEN w.actual_orders  ELSE 0 END) AS qtd_actual,
           SUM(CASE WHEN w.is_elapsed THEN w.planned_orders ELSE 0 END) AS qtd_plan,
           SUM(w.planned_orders) AS quarter_plan,
           SUM(CASE WHEN w.is_elapsed THEN w.actual_orders ELSE 0 END)
             + ROUND(MAX(l.run_rate) * SUM(CASE WHEN w.is_elapsed THEN 0 ELSE 1 END)) AS quarter_forecast,
           SUM(CASE WHEN w.is_elapsed THEN 0 ELSE 1 END) AS weeks_left
    FROM weekly w
    CROSS JOIN params p
    LEFT JOIN last4 l ON l.region = w.region
    GROUP BY w.region
),
with_total AS (
    SELECT * FROM by_region
    UNION ALL
    SELECT 'Total', SUM(week_actual), SUM(week_plan), SUM(qtd_actual), SUM(qtd_plan),
           SUM(quarter_plan), SUM(quarter_forecast), MAX(weeks_left)
    FROM by_region
)
SELECT region,
       week_actual, week_plan,
       ROUND(100.0 * week_actual / NULLIF(week_plan, 0) - 100, 1) AS week_vs_plan_pct,
       qtd_actual, qtd_plan,
       ROUND(100.0 * qtd_actual / NULLIF(qtd_plan, 0) - 100, 1) AS qtd_vs_plan_pct,
       quarter_plan, quarter_forecast,
       ROUND(100.0 * quarter_forecast / NULLIF(quarter_plan, 0) - 100, 1) AS forecast_vs_plan_pct,
       weeks_left
FROM with_total
ORDER BY CASE WHEN region = 'Total' THEN 1 ELSE 0 END, qtd_actual DESC;
