-- Step 6: dive deep - WHERE did the extra late deliveries come from?
--
-- Compares the CURRENT period (the 4 promised weeks ending with the WBR week)
-- with a BASELINE (the 8 weeks before that). For every segment of five
-- dimensions it computes:
--   excess_late = current orders due x (current late rate - baseline late rate)
-- i.e. how many more orders were late than if the segment had kept its
-- baseline late rate. Segments are ranked by their share of the total excess.
-- Segments with under 100 orders due in the current period are left out as noise.

WITH params AS (
    SELECT week_start AS wbr_week, CAST(week_start + INTERVAL '7 days' AS TIMESTAMP) AS snapshot_at
    FROM olist.wbr_params
),
due AS (
    SELECT f.*,
           CASE WHEN f.promised_week > p.wbr_week - 28 THEN 'current' ELSE 'baseline' END AS period,
           CASE WHEN f.delivered_at < p.snapshot_at AND f.delivered_on_time THEN 0 ELSE 1 END AS is_late,
           CASE WHEN f.distance_km IS NULL THEN 'unknown'
                WHEN f.distance_km <  250 THEN '1. <250 km'
                WHEN f.distance_km <  750 THEN '2. 250-750 km'
                WHEN f.distance_km < 1500 THEN '3. 750-1,500 km'
                ELSE '4. 1,500+ km' END AS distance_band
    FROM olist.fct_orders f
    CROSS JOIN params p
    WHERE NOT f.is_canceled
      AND f.promised_week >  p.wbr_week - 84     -- 12 weeks: 8 baseline + 4 current
      AND f.promised_week <= p.wbr_week
),
segments AS (
    SELECT 'customer_region' AS dimension, customer_region AS segment, period, is_late FROM due
    UNION ALL SELECT 'customer_state', customer_state, period, is_late FROM due
    UNION ALL SELECT 'seller_state', seller_state, period, is_late FROM due
    UNION ALL SELECT 'category', category, period, is_late FROM due
    UNION ALL SELECT 'distance_band', distance_band, period, is_late FROM due
),
rates AS (
    SELECT dimension, segment,
           SUM(CASE WHEN period = 'baseline' THEN 1 ELSE 0 END) AS baseline_due,
           SUM(CASE WHEN period = 'baseline' THEN is_late ELSE 0 END) AS baseline_late,
           SUM(CASE WHEN period = 'current'  THEN 1 ELSE 0 END) AS current_due,
           SUM(CASE WHEN period = 'current'  THEN is_late ELSE 0 END) AS current_late
    FROM segments
    GROUP BY dimension, segment
),
excess AS (
    SELECT r.*,
           ROUND(100.0 * baseline_late / NULLIF(baseline_due, 0), 2) AS baseline_late_pct,
           ROUND(100.0 * current_late  / NULLIF(current_due, 0), 2)  AS current_late_pct,
           ROUND(current_due * (1.0 * current_late / NULLIF(current_due, 0)
                              - 1.0 * baseline_late / NULLIF(baseline_due, 0)), 1) AS excess_late
    FROM rates r
    WHERE current_due >= 100 AND baseline_due > 0
)
SELECT dimension, segment,
       baseline_due, baseline_late_pct, current_due, current_late_pct,
       ROUND(current_late_pct - baseline_late_pct, 2) AS late_pct_change_pp,
       excess_late,
       ROUND(100.0 * GREATEST(excess_late, 0)
             / NULLIF(SUM(GREATEST(excess_late, 0)) OVER (PARTITION BY dimension), 0), 1) AS share_of_excess_pct,
       ROW_NUMBER() OVER (PARTITION BY dimension ORDER BY excess_late DESC) AS rank_in_dimension
FROM excess
ORDER BY dimension, excess_late DESC;
