-- Step 1: data-quality checks on the raw Olist tables, run BEFORE any KPI.
-- Each check counts the rows it affects and says what the pipeline does about them:
--   excluded  - kept out of every metric
--   corrected - kept, with the bad field set to NULL so it can't skew an average
--   flagged   - kept, reported so a stakeholder can follow up
-- Dialect: PostgreSQL (runs unchanged on DuckDB).

WITH item_totals AS (
    SELECT order_id, SUM(price + freight_value) AS item_value
    FROM olist.order_items
    GROUP BY order_id
),
payment_totals AS (
    SELECT order_id, SUM(payment_value) AS paid_value
    FROM olist.order_payments
    GROUP BY order_id
),
daily_deliveries AS (
    SELECT CAST(order_delivered_customer_date AS DATE) AS day, COUNT(*) AS deliveries
    FROM olist.orders
    WHERE order_delivered_customer_date IS NOT NULL
    GROUP BY 1
),
delivery_gaps AS (
    -- A weekday with under 25% of the deliveries the same weekday averaged over
    -- the previous 4 weeks: delivery events were probably not recorded that day.
    -- National holidays are expected to be quiet, and days after the last
    -- purchase in the extract are expected to tail off, so both are skipped.
    SELECT d.day
    FROM daily_deliveries d
    JOIN daily_deliveries prev
      ON prev.day IN (d.day - 7, d.day - 14, d.day - 21, d.day - 28)
    LEFT JOIN olist.br_holidays h ON h.holiday_date = d.day
    WHERE EXTRACT(isodow FROM d.day) BETWEEN 1 AND 5
      AND h.holiday_date IS NULL
      AND d.day <= (SELECT MAX(purchase_day) - 7
                    FROM (SELECT CAST(order_purchase_timestamp AS DATE) AS purchase_day
                          FROM olist.orders GROUP BY 1 HAVING COUNT(*) >= 50) busy_days)
    GROUP BY d.day, d.deliveries
    HAVING COUNT(*) = 4 AND AVG(prev.deliveries) >= 50 AND d.deliveries < 0.25 * AVG(prev.deliveries)
),
checks AS (
    -- Orders with no item rows: no product, seller or value, so nothing to report on.
    -- Anti-join: LEFT JOIN, then keep rows where the right side is missing.
    SELECT 'order_without_items' AS check_name, 'excluded' AS action,
           COUNT(*) AS rows_affected,
           'Order has no rows in order_items (mostly canceled/unavailable)' AS description
    FROM olist.orders o
    LEFT JOIN olist.order_items i ON i.order_id = o.order_id
    WHERE i.order_id IS NULL

    UNION ALL
    SELECT 'delivered_without_delivery_date', 'excluded', COUNT(*),
           'Status is delivered but the customer delivery date is missing'
    FROM olist.orders
    WHERE order_status = 'delivered' AND order_delivered_customer_date IS NULL

    UNION ALL
    SELECT 'canceled_but_delivered', 'flagged', COUNT(*),
           'Status is canceled but a customer delivery date exists'
    FROM olist.orders
    WHERE order_status = 'canceled' AND order_delivered_customer_date IS NOT NULL

    UNION ALL
    SELECT 'carrier_handoff_before_purchase', 'corrected', COUNT(*),
           'Carrier pickup is earlier than the purchase; seller leg set to NULL'
    FROM olist.orders
    WHERE order_delivered_carrier_date < order_purchase_timestamp

    UNION ALL
    SELECT 'delivered_before_carrier_handoff', 'corrected', COUNT(*),
           'Customer delivery is earlier than carrier pickup; carrier leg set to NULL'
    FROM olist.orders
    WHERE order_delivered_customer_date < order_delivered_carrier_date

    UNION ALL
    SELECT 'shipping_limit_outlier', 'corrected', COUNT(*),
           'Seller shipping deadline more than 60 days after purchase (e.g. year 2020); item left out of dispatch SLA'
    FROM olist.order_items i
    JOIN olist.orders o ON o.order_id = i.order_id
    WHERE i.shipping_limit_date > o.order_purchase_timestamp + INTERVAL '60 days'

    UNION ALL
    SELECT 'delivery_event_gap_days', 'flagged', COUNT(*),
           'Non-holiday weekdays with under 25% of normal delivery events (e.g. 16-19 Jul 2018); delivered-volume figures for those weeks are understated'
    FROM delivery_gaps

    UNION ALL
    SELECT 'payment_differs_from_items', 'flagged', COUNT(*),
           'Sum of payments differs from items + freight by more than 0.01 BRL'
    FROM item_totals it
    JOIN payment_totals pt ON pt.order_id = it.order_id
    WHERE ABS(it.item_value - pt.paid_value) > 0.01

    UNION ALL
    SELECT 'order_without_payment', 'flagged', COUNT(*),
           'Order has no payment row'
    FROM olist.orders o
    LEFT JOIN payment_totals pt ON pt.order_id = o.order_id
    WHERE pt.order_id IS NULL

    UNION ALL
    SELECT 'order_with_multiple_reviews', 'corrected', COUNT(*),
           'More than one review for an order; only the latest is used'
    FROM (SELECT order_id FROM olist.order_reviews GROUP BY order_id HAVING COUNT(*) > 1) x

    UNION ALL
    SELECT 'review_id_reused', 'flagged', COUNT(*),
           'Same review_id attached to more than one order'
    FROM (SELECT review_id FROM olist.order_reviews GROUP BY review_id HAVING COUNT(DISTINCT order_id) > 1) x

    UNION ALL
    SELECT 'product_without_category', 'corrected', COUNT(*),
           'Product has no category; reported as "unknown"'
    FROM olist.products
    WHERE product_category_name IS NULL

    UNION ALL
    SELECT 'category_without_translation', 'corrected', COUNT(DISTINCT p.product_category_name),
           'Category missing from the English translation table; Portuguese name kept'
    FROM olist.products p
    LEFT JOIN olist.category_translation t ON t.product_category_name = p.product_category_name
    WHERE p.product_category_name IS NOT NULL AND t.product_category_name IS NULL

    UNION ALL
    SELECT 'customer_zip_not_geocoded', 'flagged', COUNT(*),
           'Customer zip prefix not in the geolocation table; distance unknown'
    FROM olist.customers c
    LEFT JOIN olist.zip_geolocation g ON g.zip_code_prefix = c.customer_zip_code_prefix
    WHERE g.zip_code_prefix IS NULL

    UNION ALL
    SELECT 'seller_zip_not_geocoded', 'flagged', COUNT(*),
           'Seller zip prefix not in the geolocation table; distance unknown'
    FROM olist.sellers s
    LEFT JOIN olist.zip_geolocation g ON g.zip_code_prefix = s.seller_zip_code_prefix
    WHERE g.zip_code_prefix IS NULL
)
SELECT check_name, action, rows_affected, description
FROM checks
ORDER BY CASE action WHEN 'excluded' THEN 1 WHEN 'corrected' THEN 2 ELSE 3 END, rows_affected DESC;
