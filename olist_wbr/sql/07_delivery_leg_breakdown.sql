-- Step 7: dive deep - WHICH PART of the delivery got slower?
--
-- An order is late when   seller leg + carrier leg  >  promised days.
--   seller leg  = purchase -> handed to the carrier   (seller's responsibility)
--   carrier leg = carrier pickup -> customer delivery (carrier's responsibility)
--   promise     = purchase -> promised delivery date  (set at checkout)
-- Comparing the current 4 weeks with the 8-week baseline shows whether lateness
-- came from sellers, from the carrier, or from a shorter promise.

WITH params AS (
    SELECT week_start AS wbr_week, CAST(week_start + INTERVAL '7 days' AS TIMESTAMP) AS snapshot_at
    FROM olist.wbr_params
),
due AS (
    SELECT f.*,
           CASE WHEN f.promised_week > p.wbr_week - 28 THEN 'current' ELSE 'baseline' END AS period,
           CASE WHEN f.delivered_at < p.snapshot_at AND f.delivered_on_time THEN 0 ELSE 1 END AS is_late
    FROM olist.fct_orders f
    CROSS JOIN params p
    WHERE NOT f.is_canceled
      AND f.promised_week >  p.wbr_week - 84
      AND f.promised_week <= p.wbr_week
),
by_period AS (
    SELECT period,
           COUNT(*)                         AS orders_due,
           ROUND(100.0 * AVG(is_late), 2)   AS late_pct,
           ROUND(AVG(promised_days), 2)     AS promised_days,
           ROUND(AVG(seller_leg_days), 2)   AS seller_leg_days,
           ROUND(AVG(carrier_leg_days), 2)  AS carrier_leg_days,
           ROUND(AVG(delivery_days), 2)     AS delivery_days,
           ROUND(100.0 * AVG(CASE WHEN seller_leg_days  > 5  THEN 1.0 ELSE 0 END), 2) AS slow_seller_leg_pct,
           ROUND(100.0 * AVG(CASE WHEN carrier_leg_days > 14 THEN 1.0 ELSE 0 END), 2) AS slow_carrier_leg_pct
    FROM due
    GROUP BY period
)
SELECT c.metric, b.value AS baseline, c.value AS current, ROUND(c.value - b.value, 2) AS change
FROM (
    SELECT 'late_pct' AS metric, late_pct AS value, period FROM by_period
    UNION ALL SELECT 'promised_days', promised_days, period FROM by_period
    UNION ALL SELECT 'seller_leg_days', seller_leg_days, period FROM by_period
    UNION ALL SELECT 'carrier_leg_days', carrier_leg_days, period FROM by_period
    UNION ALL SELECT 'delivery_days', delivery_days, period FROM by_period
    UNION ALL SELECT 'slow_seller_leg_pct (>5 days)', slow_seller_leg_pct, period FROM by_period
    UNION ALL SELECT 'slow_carrier_leg_pct (>14 days)', slow_carrier_leg_pct, period FROM by_period
    UNION ALL SELECT 'orders_due', orders_due, period FROM by_period
) c
JOIN (
    SELECT 'late_pct' AS metric, late_pct AS value FROM by_period WHERE period = 'baseline'
    UNION ALL SELECT 'promised_days', promised_days FROM by_period WHERE period = 'baseline'
    UNION ALL SELECT 'seller_leg_days', seller_leg_days FROM by_period WHERE period = 'baseline'
    UNION ALL SELECT 'carrier_leg_days', carrier_leg_days FROM by_period WHERE period = 'baseline'
    UNION ALL SELECT 'delivery_days', delivery_days FROM by_period WHERE period = 'baseline'
    UNION ALL SELECT 'slow_seller_leg_pct (>5 days)', slow_seller_leg_pct FROM by_period WHERE period = 'baseline'
    UNION ALL SELECT 'slow_carrier_leg_pct (>14 days)', slow_carrier_leg_pct FROM by_period WHERE period = 'baseline'
    UNION ALL SELECT 'orders_due', orders_due FROM by_period WHERE period = 'baseline'
) b ON b.metric = c.metric
WHERE c.period = 'current'
ORDER BY CASE c.metric WHEN 'orders_due' THEN 0 WHEN 'late_pct' THEN 1 WHEN 'promised_days' THEN 2
                       WHEN 'seller_leg_days' THEN 3 WHEN 'carrier_leg_days' THEN 4 ELSE 5 END, c.metric;
