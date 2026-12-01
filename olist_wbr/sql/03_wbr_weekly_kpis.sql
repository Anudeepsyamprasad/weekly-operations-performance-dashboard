-- Step 3: the WBR's weekly KPI table, 13 weeks ending with the WBR week.
--
-- Each metric is counted in the week it belongs to:
--   orders, GMV, cancel %        -> week the order was PLACED
--   on-time %                    -> week the delivery was PROMISED (so a week's
--                                   number is final once that week ends)
--   delivery days                -> week the order was DELIVERED
--   seller dispatch on-time %    -> week of the seller's shipping DEADLINE
--   1-2 star review %            -> week the review was WRITTEN
--   open backlog                 -> orders placed but not delivered at week end
-- Everything is "as of" the end of the WBR week (olist.wbr_params), so replaying
-- an old week never uses information that arrived later.
-- Adds week-over-week change (LAG), a 4-week average and the AOP target.

WITH params AS (
    SELECT week_start AS wbr_week, CAST(week_start + INTERVAL '7 days' AS TIMESTAMP) AS snapshot_at
    FROM olist.wbr_params
),
weeks AS (   -- calendar spine, so a week with no orders still gets a row
    SELECT CAST(g.week_ts AS DATE) AS week_start
    FROM params p,
         generate_series(CAST(p.wbr_week - INTERVAL '30 weeks' AS TIMESTAMP),
                         CAST(p.wbr_week AS TIMESTAMP), INTERVAL '7 days') AS g(week_ts)
),
placed AS (
    SELECT purchase_week AS week_start,
           COUNT(*) AS orders,
           ROUND(SUM(gmv), 0) AS gmv_brl,
           ROUND(100.0 * AVG(CASE WHEN is_canceled THEN 1 ELSE 0 END), 2) AS cancel_pct
    FROM olist.fct_orders
    GROUP BY purchase_week
),
promised AS (
    SELECT promised_week AS week_start,
           COUNT(*) AS orders_due,
           ROUND(100.0 * AVG(CASE WHEN delivered_at < p.snapshot_at AND delivered_on_time
                                  THEN 1 ELSE 0 END), 2) AS on_time_pct
    FROM olist.fct_orders, params p
    WHERE NOT is_canceled
    GROUP BY promised_week
),
delivered AS (
    SELECT delivered_week AS week_start,
           COUNT(*) AS orders_delivered,
           ROUND(AVG(delivery_days), 2) AS delivery_days,
           ROUND(AVG(seller_leg_days), 2) AS seller_leg_days,
           ROUND(AVG(carrier_leg_days), 2) AS carrier_leg_days
    FROM olist.fct_orders
    WHERE delivered_at IS NOT NULL
    GROUP BY delivered_week
),
dispatch AS (
    SELECT CAST(DATE_TRUNC('week', i.shipping_limit_date) AS DATE) AS week_start,
           ROUND(100.0 * AVG(CASE WHEN i.carrier_pickup_at <= i.shipping_limit_date
                                   AND i.carrier_pickup_at < p.snapshot_at
                                  THEN 1 ELSE 0 END), 2) AS dispatch_on_time_pct
    FROM olist.fct_order_items i
    JOIN olist.fct_orders o ON o.order_id = i.order_id
    CROSS JOIN params p
    WHERE i.shipping_limit_date IS NOT NULL AND NOT o.is_canceled
    GROUP BY 1
),
reviews AS (
    SELECT CAST(DATE_TRUNC('week', review_creation_date) AS DATE) AS week_start,
           COUNT(*) AS reviews,
           ROUND(AVG(review_score), 2) AS avg_review,
           ROUND(100.0 * AVG(CASE WHEN review_score <= 2 THEN 1 ELSE 0 END), 2) AS low_review_pct
    FROM olist.fct_orders
    WHERE review_score IS NOT NULL
    GROUP BY 1
),
backlog AS (
    SELECT w.week_start,
           COUNT(o.order_id) AS open_backlog
    FROM weeks w
    LEFT JOIN olist.fct_orders o
           ON o.purchased_at < w.week_start + INTERVAL '7 days'
          AND NOT o.is_canceled
          AND (o.delivered_at IS NULL OR o.delivered_at >= w.week_start + INTERVAL '7 days')
          AND o.purchased_at >= w.week_start - INTERVAL '90 days'   -- older open orders are treated as lost
    GROUP BY w.week_start
),
targets AS (
    SELECT MAX(CASE WHEN metric = 'on_time_pct'          THEN target END) AS on_time_target,
           MAX(CASE WHEN metric = 'delivery_days'        THEN target END) AS delivery_days_target,
           MAX(CASE WHEN metric = 'dispatch_on_time_pct' THEN target END) AS dispatch_target,
           MAX(CASE WHEN metric = 'low_review_pct'       THEN target END) AS low_review_target,
           MAX(CASE WHEN metric = 'cancel_pct'           THEN target END) AS cancel_target
    FROM olist.targets
),
joined AS (
    SELECT w.week_start,
           pl.orders, pl.gmv_brl, pl.cancel_pct,
           pr.orders_due, pr.on_time_pct,
           d.orders_delivered, d.delivery_days, d.seller_leg_days, d.carrier_leg_days,
           ds.dispatch_on_time_pct,
           r.reviews, r.avg_review, r.low_review_pct,
           b.open_backlog
    FROM weeks w
    LEFT JOIN placed    pl ON pl.week_start = w.week_start
    LEFT JOIN promised  pr ON pr.week_start = w.week_start
    LEFT JOIN delivered d  ON d.week_start  = w.week_start
    LEFT JOIN dispatch  ds ON ds.week_start = w.week_start
    LEFT JOIN reviews   r  ON r.week_start  = w.week_start
    LEFT JOIN backlog   b  ON b.week_start  = w.week_start
),
with_trend AS (
    SELECT j.*,
           ROUND(on_time_pct   - LAG(on_time_pct)   OVER (ORDER BY week_start), 2) AS on_time_wow_pp,
           ROUND(delivery_days - LAG(delivery_days) OVER (ORDER BY week_start), 2) AS delivery_days_wow,
           ROUND(100.0 * orders / NULLIF(LAG(orders) OVER (ORDER BY week_start), 0) - 100, 1) AS orders_wow_pct,
           ROUND(AVG(on_time_pct) OVER (ORDER BY week_start ROWS BETWEEN 3 PRECEDING AND CURRENT ROW), 2)
               AS on_time_4wk_avg,
           ROUND(AVG(low_review_pct) OVER (ORDER BY week_start ROWS BETWEEN 3 PRECEDING AND CURRENT ROW), 2)
               AS low_review_4wk_avg
    FROM joined j
)
SELECT t.*,
       tg.on_time_target, tg.delivery_days_target, tg.dispatch_target,
       tg.low_review_target, tg.cancel_target,
       t.on_time_pct >= tg.on_time_target            AS on_time_met,
       t.delivery_days <= tg.delivery_days_target    AS delivery_days_met,
       t.dispatch_on_time_pct >= tg.dispatch_target  AS dispatch_met,
       t.low_review_pct <= tg.low_review_target      AS low_review_met,
       t.cancel_pct <= tg.cancel_target              AS cancel_met
FROM with_trend t
CROSS JOIN targets tg
CROSS JOIN params p
WHERE t.week_start > p.wbr_week - INTERVAL '13 weeks'
ORDER BY t.week_start;
