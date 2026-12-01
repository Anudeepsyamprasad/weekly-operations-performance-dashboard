-- Ad-hoc request (see docs/request_log.md, request 4):
-- "Dispatch on-time has missed 90% two weeks running. Which sellers should
--  the account team call first?"
--
-- Sellers with at least 20 items due for dispatch in the last 4 weeks up to
-- the WBR week, ranked by how many items they handed to the carrier late.
-- Also shows whether their late dispatch reached the customer (late delivery
-- rate and 1-2 star share), so the call list is about customer impact,
-- not just a missed internal deadline.

WITH params AS (
    SELECT week_start AS wbr_week, CAST(week_start + INTERVAL '7 days' AS TIMESTAMP) AS snapshot_at
    FROM olist.wbr_params
),
items AS (
    SELECT i.seller_id, i.order_id,
           CASE WHEN i.carrier_pickup_at <= i.shipping_limit_date AND i.carrier_pickup_at < p.snapshot_at
                THEN 0 ELSE 1 END AS dispatched_late
    FROM olist.fct_order_items i
    JOIN olist.fct_orders o ON o.order_id = i.order_id
    CROSS JOIN params p
    WHERE NOT o.is_canceled
      AND i.shipping_limit_date >= p.wbr_week - INTERVAL '21 days'
      AND i.shipping_limit_date <  p.snapshot_at
)
SELECT s.seller_id,
       s.seller_state,
       COUNT(*)                                       AS items_due,
       SUM(it.dispatched_late)                        AS items_dispatched_late,
       ROUND(100.0 * AVG(it.dispatched_late), 1)      AS dispatch_late_pct,
       ROUND(100.0 * AVG(CASE WHEN o.delivered_on_time THEN 0.0 ELSE 1.0 END)
                 FILTER (WHERE o.delivered_at IS NOT NULL), 1)       AS order_late_pct,
       ROUND(100.0 * AVG(CASE WHEN o.review_score <= 2 THEN 1.0 ELSE 0 END)
                 FILTER (WHERE o.review_score IS NOT NULL), 1)       AS low_review_pct
FROM items it
JOIN olist.dim_seller s ON s.seller_id = it.seller_id
JOIN olist.fct_orders o ON o.order_id = it.order_id
GROUP BY s.seller_id, s.seller_state
HAVING COUNT(*) >= 20
ORDER BY items_dispatched_late DESC, dispatch_late_pct DESC
LIMIT 10;
