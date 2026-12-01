-- Step 8: what late deliveries cost in customer experience.
--
-- Compares reviews of late vs on-time orders (all history up to the WBR week),
-- then estimates how many extra 1-2 star reviews the CURRENT period's excess
-- late orders will cause:
--   extra low reviews = excess late orders x (low-review rate late - low-review rate on time)
--                       x share of orders that get reviewed
-- This turns "on-time fell 5 points" into a customer number a stakeholder can act on.

WITH params AS (
    SELECT week_start AS wbr_week, CAST(week_start + INTERVAL '7 days' AS TIMESTAMP) AS snapshot_at
    FROM olist.wbr_params
),
history AS (
    SELECT CASE WHEN f.delivered_on_time THEN 'on_time' ELSE 'late' END AS delivery,
           COUNT(*) AS delivered_orders,
           COUNT(f.review_score) AS reviewed_orders,
           AVG(f.review_score) AS avg_review,
           AVG(CASE WHEN f.review_score <= 2 THEN 1.0 ELSE 0 END)
               FILTER (WHERE f.review_score IS NOT NULL) AS low_review_rate
    FROM olist.fct_orders f
    CROSS JOIN params p
    WHERE f.delivered_at IS NOT NULL
      AND f.review_creation_date < p.snapshot_at
    GROUP BY 1
),
periods AS (
    SELECT SUM(CASE WHEN f.promised_week >  p.wbr_week - 28 THEN 1 ELSE 0 END) AS current_due,
           SUM(CASE WHEN f.promised_week >  p.wbr_week - 28
                     AND NOT (f.delivered_at < p.snapshot_at AND f.delivered_on_time) THEN 1 ELSE 0 END) AS current_late,
           SUM(CASE WHEN f.promised_week <= p.wbr_week - 28 THEN 1 ELSE 0 END) AS baseline_due,
           SUM(CASE WHEN f.promised_week <= p.wbr_week - 28
                     AND NOT (f.delivered_at < p.snapshot_at AND f.delivered_on_time) THEN 1 ELSE 0 END) AS baseline_late
    FROM olist.fct_orders f
    CROSS JOIN params p
    WHERE NOT f.is_canceled
      AND f.promised_week > p.wbr_week - 84 AND f.promised_week <= p.wbr_week
),
summary AS (
    SELECT l.avg_review AS late_avg_review, o.avg_review AS on_time_avg_review,
           l.low_review_rate AS late_low_rate, o.low_review_rate AS on_time_low_rate,
           1.0 * (l.reviewed_orders + o.reviewed_orders) / (l.delivered_orders + o.delivered_orders) AS review_rate,
           pr.current_due, pr.current_late,
           pr.current_late - pr.current_due * (1.0 * pr.baseline_late / NULLIF(pr.baseline_due, 0)) AS excess_late
    FROM history l
    JOIN history o ON o.delivery = 'on_time'
    CROSS JOIN periods pr
    WHERE l.delivery = 'late'
)
SELECT ROUND(late_avg_review, 2)            AS late_avg_review,
       ROUND(on_time_avg_review, 2)         AS on_time_avg_review,
       ROUND(100 * late_low_rate, 1)        AS late_low_review_pct,
       ROUND(100 * on_time_low_rate, 1)     AS on_time_low_review_pct,
       ROUND(late_low_rate / NULLIF(on_time_low_rate, 0), 1) AS low_review_multiple,
       current_due, current_late,
       ROUND(excess_late, 0)                AS current_excess_late,
       ROUND(GREATEST(excess_late, 0) * (late_low_rate - on_time_low_rate) * review_rate, 0)
                                            AS extra_low_reviews_expected
FROM summary;
