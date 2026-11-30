-- Step 2: build a small star schema from the 8 raw tables.
--   dim_state_region  state -> region (5 Brazilian regions; the WBR's "sites")
--   dim_product       product + English category (LEFT JOIN keeps untranslated ones)
--   dim_seller        seller + state + region
--   fct_order_items   one row per item: dispatch deadline vs carrier pickup
--   fct_orders        one row per order: customer, seller, category, value,
--                     promise, legs, distance, latest review, on-time flag
-- Rows failing the "excluded" checks in step 1 never reach fct_orders.
-- Dialect: PostgreSQL (runs unchanged on DuckDB).

CREATE OR REPLACE TABLE olist.dim_state_region AS
SELECT * FROM (VALUES
    ('SP', 'Southeast'), ('RJ', 'Southeast'), ('MG', 'Southeast'), ('ES', 'Southeast'),
    ('PR', 'South'), ('SC', 'South'), ('RS', 'South'),
    ('DF', 'Center-West'), ('GO', 'Center-West'), ('MT', 'Center-West'), ('MS', 'Center-West'),
    ('BA', 'Northeast'), ('PE', 'Northeast'), ('CE', 'Northeast'), ('MA', 'Northeast'),
    ('PB', 'Northeast'), ('RN', 'Northeast'), ('AL', 'Northeast'), ('SE', 'Northeast'), ('PI', 'Northeast'),
    ('AM', 'North'), ('PA', 'North'), ('RO', 'North'), ('AC', 'North'), ('AP', 'North'),
    ('RR', 'North'), ('TO', 'North')
) AS t(state, region);

CREATE OR REPLACE TABLE olist.dim_product AS
SELECT p.product_id,
       COALESCE(t.product_category_name_english, p.product_category_name, 'unknown') AS category
FROM olist.products p
LEFT JOIN olist.category_translation t
       ON t.product_category_name = p.product_category_name;

CREATE OR REPLACE TABLE olist.dim_seller AS
SELECT s.seller_id, s.seller_state, r.region AS seller_region,
       g.lat AS seller_lat, g.lng AS seller_lng
FROM olist.sellers s
LEFT JOIN olist.dim_state_region r ON r.state = s.seller_state
LEFT JOIN olist.zip_geolocation g ON g.zip_code_prefix = s.seller_zip_code_prefix;

CREATE OR REPLACE TABLE olist.fct_order_items AS
SELECT i.order_id, i.order_item_id, i.seller_id, i.product_id,
       i.price, i.freight_value,
       -- deadlines more than 60 days out are data errors (step 1); leave them out of the SLA
       CASE WHEN i.shipping_limit_date <= o.order_purchase_timestamp + INTERVAL '60 days'
            THEN i.shipping_limit_date END AS shipping_limit_date,
       CASE WHEN o.order_delivered_carrier_date >= o.order_purchase_timestamp
            THEN o.order_delivered_carrier_date END AS carrier_pickup_at
FROM olist.order_items i
JOIN olist.orders o ON o.order_id = i.order_id;

CREATE OR REPLACE TABLE olist.fct_orders AS
WITH items AS (
    SELECT order_id,
           COUNT(*) AS items,
           COUNT(DISTINCT seller_id) AS sellers,
           SUM(price) AS item_value,
           SUM(freight_value) AS freight_value
    FROM olist.order_items
    GROUP BY order_id
),
main_item AS (   -- the highest-priced item decides the order's seller and category
    SELECT order_id, seller_id, product_id,
           ROW_NUMBER() OVER (PARTITION BY order_id ORDER BY price DESC, order_item_id) AS rn
    FROM olist.order_items
),
latest_review AS (
    SELECT order_id, review_score, review_creation_date,
           ROW_NUMBER() OVER (PARTITION BY order_id
                              ORDER BY review_answer_timestamp DESC, review_id) AS rn
    FROM olist.order_reviews
),
base AS (
    SELECT o.order_id, o.order_status,
           o.order_purchase_timestamp  AS purchased_at,
           o.order_approved_at         AS approved_at,
           CASE WHEN o.order_delivered_carrier_date >= o.order_purchase_timestamp
                THEN o.order_delivered_carrier_date END AS carrier_pickup_at,
           o.order_delivered_customer_date AS delivered_at,
           o.order_estimated_delivery_date AS promised_date,
           c.customer_unique_id, c.customer_state, cr.region AS customer_region,
           cg.lat AS customer_lat, cg.lng AS customer_lng,
           mi.seller_id, ds.seller_state, ds.seller_region, ds.seller_lat, ds.seller_lng,
           dp.category,
           it.items, it.sellers, it.item_value, it.freight_value,
           lr.review_score, lr.review_creation_date
    FROM olist.orders o
    JOIN items it                      ON it.order_id = o.order_id      -- drops orders without items
    JOIN main_item mi                  ON mi.order_id = o.order_id AND mi.rn = 1
    JOIN olist.customers c             ON c.customer_id = o.customer_id
    LEFT JOIN olist.dim_state_region cr ON cr.state = c.customer_state
    LEFT JOIN olist.zip_geolocation cg ON cg.zip_code_prefix = c.customer_zip_code_prefix
    LEFT JOIN olist.dim_seller ds      ON ds.seller_id = mi.seller_id
    LEFT JOIN olist.dim_product dp     ON dp.product_id = mi.product_id
    LEFT JOIN latest_review lr         ON lr.order_id = o.order_id AND lr.rn = 1
    WHERE NOT (o.order_status = 'delivered' AND o.order_delivered_customer_date IS NULL)
)
SELECT b.*,
       item_value + freight_value AS gmv,
       order_status IN ('canceled', 'unavailable') AS is_canceled,
       EXTRACT(EPOCH FROM (promised_date - purchased_at)) / 86400.0 AS promised_days,
       EXTRACT(EPOCH FROM (carrier_pickup_at - purchased_at)) / 86400.0 AS seller_leg_days,
       CASE WHEN delivered_at >= carrier_pickup_at
            THEN EXTRACT(EPOCH FROM (delivered_at - carrier_pickup_at)) / 86400.0 END AS carrier_leg_days,
       EXTRACT(EPOCH FROM (delivered_at - purchased_at)) / 86400.0 AS delivery_days,
       -- on time = delivered on or before the promised calendar day
       CASE WHEN delivered_at IS NOT NULL
            THEN CAST(delivered_at AS DATE) <= CAST(promised_date AS DATE) END AS delivered_on_time,
       -- great-circle distance between seller and customer zip prefixes
       ROUND(CAST(2 * 6371 * ASIN(SQRT(
             POWER(SIN(RADIANS(customer_lat - seller_lat) / 2), 2)
           + COS(RADIANS(seller_lat)) * COS(RADIANS(customer_lat))
             * POWER(SIN(RADIANS(customer_lng - seller_lng) / 2), 2)
       )) AS NUMERIC), 0) AS distance_km,
       CAST(DATE_TRUNC('week', purchased_at) AS DATE) AS purchase_week,
       CAST(DATE_TRUNC('week', promised_date) AS DATE) AS promised_week,
       CAST(DATE_TRUNC('week', delivered_at) AS DATE) AS delivered_week
FROM base b;
