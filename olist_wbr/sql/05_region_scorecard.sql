-- Step 5: region scorecard for the WBR week (customer region = where the
-- order is delivered). Each region's on-time %, delivery days and 1-2 star
-- share this week, the change vs last week, and the gap to target.

WITH params AS (
    SELECT week_start AS wbr_week, CAST(week_start + INTERVAL '7 days' AS TIMESTAMP) AS snapshot_at
    FROM olist.wbr_params
),
on_time AS (
    SELECT f.customer_region AS region, f.promised_week AS week_start,
           COUNT(*) AS orders_due,
           100.0 * AVG(CASE WHEN f.delivered_at < p.snapshot_at AND f.delivered_on_time THEN 1 ELSE 0 END) AS on_time_pct
    FROM olist.fct_orders f CROSS JOIN params p
    WHERE NOT f.is_canceled
      AND f.promised_week IN (p.wbr_week, p.wbr_week - 7)
    GROUP BY 1, 2
),
speed AS (
    SELECT f.customer_region AS region, f.delivered_week AS week_start,
           AVG(f.delivery_days) AS delivery_days
    FROM olist.fct_orders f CROSS JOIN params p
    WHERE f.delivered_week IN (p.wbr_week, p.wbr_week - 7)
    GROUP BY 1, 2
),
reviews AS (
    SELECT f.customer_region AS region,
           CAST(DATE_TRUNC('week', f.review_creation_date) AS DATE) AS week_start,
           100.0 * AVG(CASE WHEN f.review_score <= 2 THEN 1 ELSE 0 END) AS low_review_pct
    FROM olist.fct_orders f CROSS JOIN params p
    WHERE f.review_score IS NOT NULL
      AND CAST(DATE_TRUNC('week', f.review_creation_date) AS DATE) IN (p.wbr_week, p.wbr_week - 7)
    GROUP BY 1, 2
),
targets AS (
    SELECT MAX(CASE WHEN metric = 'on_time_pct' THEN target END) AS on_time_target
    FROM olist.targets
)
SELECT r.region,
       cur.orders_due,
       ROUND(cur.on_time_pct, 2)                         AS on_time_pct,
       ROUND(cur.on_time_pct - prev.on_time_pct, 2)      AS on_time_wow_pp,
       ROUND(cur.on_time_pct - t.on_time_target, 2)      AS on_time_vs_target_pp,
       ROUND(sc.delivery_days, 2)                        AS delivery_days,
       ROUND(sc.delivery_days - sp.delivery_days, 2)     AS delivery_days_wow,
       ROUND(rc.low_review_pct, 2)                       AS low_review_pct,
       ROUND(rc.low_review_pct - rp.low_review_pct, 2)   AS low_review_wow_pp
FROM (SELECT DISTINCT region FROM olist.dim_state_region) r
CROSS JOIN params p
CROSS JOIN targets t
LEFT JOIN on_time cur ON cur.region = r.region AND cur.week_start = p.wbr_week
LEFT JOIN on_time prev ON prev.region = r.region AND prev.week_start = p.wbr_week - 7
LEFT JOIN speed sc    ON sc.region = r.region AND sc.week_start = p.wbr_week
LEFT JOIN speed sp    ON sp.region = r.region AND sp.week_start = p.wbr_week - 7
LEFT JOIN reviews rc  ON rc.region = r.region AND rc.week_start = p.wbr_week
LEFT JOIN reviews rp  ON rp.region = r.region AND rp.week_start = p.wbr_week - 7
ORDER BY cur.orders_due DESC NULLS LAST;
