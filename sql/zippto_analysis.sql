-- Zippto Night Owl: reproducible analysis (DuckDB SQL)
-- Run from the project root after placing source CSVs beside README.md.
-- Source customer-level/raw files are intentionally not committed to the public repo.

CREATE OR REPLACE TEMP VIEW raw_orders AS
SELECT * FROM read_csv_auto('orders.csv', all_varchar=true, header=true);
CREATE OR REPLACE TEMP VIEW raw_stores AS
SELECT * FROM read_csv_auto('stores.csv', all_varchar=true, header=true);
CREATE OR REPLACE TEMP VIEW raw_rider_cost AS
SELECT * FROM read_csv_auto('cost_rider_by_hour.csv', all_varchar=true, header=true);
CREATE OR REPLACE TEMP VIEW raw_assignment AS
SELECT * FROM read_csv_auto('experiment_assignment.csv', all_varchar=true, header=true);

-- Convert mixed timestamps to IST and normalize city spelling before analysis.
CREATE OR REPLACE TEMP VIEW orders_normalized AS
SELECT
  *,
  CASE lower(trim(city))
    WHEN 'bangalore' THEN 'Bengaluru' WHEN 'blr' THEN 'Bengaluru' WHEN 'bengaluru' THEN 'Bengaluru'
    WHEN 'mumbai' THEN 'Mumbai' WHEN 'bombay' THEN 'Mumbai'
    WHEN 'gurgaon' THEN 'Gurugram' WHEN 'gurugram' THEN 'Gurugram'
    WHEN 'hyd' THEN 'Hyderabad' WHEN 'hyderabad' THEN 'Hyderabad'
    ELSE NULL END AS city_clean,
  CASE WHEN right(created_at, 1) = 'Z'
       THEN CAST(replace(replace(created_at, 'T', ' '), 'Z', '') AS TIMESTAMP) + INTERVAL 330 MINUTE
       ELSE CAST(created_at AS TIMESTAMP) END AS created_ist,
  CAST(gmv AS DOUBLE) AS gmv_num,
  CAST(discount AS DOUBLE) AS discount_num,
  CAST(delivery_fee AS DOUBLE) AS delivery_fee_num,
  CAST(promised_minutes AS INTEGER) AS promised_num,
  try_cast(delivered_minutes AS DOUBLE) AS delivered_num,
  lower(is_test) IN ('true','1','t') AS is_test_bool
FROM raw_orders;

-- One row per order_id. Duplicate source copies have same normalized business values/time.
CREATE OR REPLACE TEMP VIEW dedup_orders AS
SELECT * EXCLUDE (rn)
FROM (
  SELECT *, row_number() OVER (PARTITION BY order_id ORDER BY created_at) AS rn
  FROM orders_normalized
)
WHERE rn = 1;

CREATE OR REPLACE TEMP VIEW refund_by_order AS
SELECT regexp_replace(order_id, '-R$', '') AS parent_order_id,
       sum(abs(gmv_num)) AS refund_gmv
FROM dedup_orders
WHERE status = 'REFUNDED' AND NOT is_test_bool
GROUP BY 1;

CREATE OR REPLACE TEMP VIEW delivered_orders AS
SELECT
  d.order_id, d.customer_id, d.store_id, d.rider_id, d.city_clean AS city,
  d.created_ist AS time_ist, CAST(d.created_ist AS DATE) AS order_date,
  extract(hour FROM d.created_ist)::INTEGER AS hour_ist,
  CASE WHEN extract(hour FROM d.created_ist) BETWEEN 0 AND 3 THEN 'night' ELSE 'day' END AS hour_band,
  d.gmv_num AS gmv, d.discount_num AS discount, d.delivery_fee_num AS delivery_fee,
  coalesce(r.refund_gmv, 0) AS refund_gmv,
  d.gmv_num - coalesce(r.refund_gmv, 0) AS net_gmv,
  d.promised_num AS promised_minutes, d.delivered_num AS delivered_minutes,
  d.delivered_num <= d.promised_num AS on_time
FROM dedup_orders d
LEFT JOIN refund_by_order r ON r.parent_order_id = d.order_id
WHERE d.status = 'DELIVERED' AND NOT d.is_test_bool;

CREATE OR REPLACE TEMP VIEW since_launch AS
SELECT *, ((date_diff('day', DATE '2026-08-03', order_date) // 7) + 1)::INTEGER AS week_number
FROM delivered_orders
WHERE time_ist >= TIMESTAMP '2026-09-28 00:00:00';

CREATE OR REPLACE TEMP VIEW store_dates AS
SELECT store_id, city_clean AS city, day_date AS order_date, 2300.0 AS store_cost
FROM (
  SELECT store_id, city AS city_clean, unnest(generate_series(
    DATE '2026-09-28', (SELECT max(order_date) FROM since_launch), INTERVAL 1 DAY
  ))::DATE AS day_date
  FROM raw_stores
  WHERE lower(night_enabled) IN ('true','1','t')
);

CREATE OR REPLACE TEMP VIEW store_night_counts AS
SELECT store_id, order_date, count(*) AS night_orders
FROM since_launch
WHERE hour_band = 'night'
GROUP BY 1,2;
CREATE OR REPLACE TEMP VIEW store_nights AS
SELECT s.store_id, s.city, s.order_date, s.store_cost,
       coalesce(c.night_orders,0) AS night_orders,
       coalesce(c.night_orders,0) = 0 AS empty_store_night
FROM store_dates s LEFT JOIN store_night_counts c USING (store_id, order_date);
CREATE OR REPLACE TEMP VIEW empty_store_city_date AS
SELECT city, order_date, sum(store_cost) AS empty_cost
FROM store_nights WHERE empty_store_night GROUP BY 1,2;
CREATE OR REPLACE TEMP VIEW city_night_counts AS
SELECT city, order_date, count(*) AS city_night_orders
FROM since_launch WHERE hour_band='night' GROUP BY 1,2;
CREATE OR REPLACE TEMP VIEW economics_orders AS
SELECT
  s.*,
  0.22 * (s.gmv - s.discount) + s.delivery_fee AS net_revenue,
  CAST(rc.rider_cost_per_order AS DOUBLE) AS rider_cost,
  7.0 AS packaging_cost,
  CASE WHEN s.hour_band='night' THEN 2300.0 / sn.night_orders ELSE 0 END AS active_store_cost_per_order,
  CASE WHEN s.hour_band='night' THEN coalesce(ec.empty_cost,0) / cnc.city_night_orders ELSE 0 END AS empty_store_cost_per_order,
  (0.22 * (s.gmv - s.discount) + s.delivery_fee)
    - CAST(rc.rider_cost_per_order AS DOUBLE) - 7.0
    - CASE WHEN s.hour_band='night' THEN 2300.0 / sn.night_orders ELSE 0 END
    - CASE WHEN s.hour_band='night' THEN coalesce(ec.empty_cost,0) / cnc.city_night_orders ELSE 0 END
    AS contribution_margin
FROM since_launch s
JOIN raw_rider_cost rc ON CAST(rc.hour AS INTEGER)=s.hour_ist
LEFT JOIN store_night_counts sn ON sn.store_id=s.store_id AND sn.order_date=s.order_date
LEFT JOIN empty_store_city_date ec ON ec.city=s.city AND ec.order_date=s.order_date
LEFT JOIN city_night_counts cnc ON cnc.city=s.city AND cnc.order_date=s.order_date;

-- Q1: delivered orders after cleaning, all 16 weeks.
SELECT count(*) AS delivered_orders_after_cleaning FROM delivered_orders;
-- Q2: net GMV by city since launch, ranked.
SELECT city, sum(net_gmv) AS net_gmv FROM since_launch GROUP BY city ORDER BY net_gmv DESC;
-- Q3: night share of delivered orders since launch.
SELECT 100.0*count(*) FILTER (WHERE hour_band='night')/count(*) AS night_share_pct FROM since_launch;
-- Q4: average GMV (AOV) for night and day.
SELECT hour_band, avg(gmv) AS aov FROM since_launch GROUP BY hour_band;
-- Q5: on-time rate for night and day.
SELECT hour_band, 100.0*avg(CASE WHEN on_time THEN 1.0 ELSE 0.0 END) AS on_time_pct FROM since_launch GROUP BY hour_band;
-- Q6: contribution margin per order, with all enabled store-nights (including zero-order nights).
SELECT hour_band, sum(contribution_margin)/count(*) AS contribution_margin_per_order,
       sum(net_revenue) AS net_revenue, sum(rider_cost) AS rider_cost,
       sum(packaging_cost) AS packaging_cost,
       sum(active_store_cost_per_order+empty_store_cost_per_order) AS store_cost
FROM economics_orders GROUP BY hour_band;
-- Q7: city with lowest night margin per order.
SELECT city, sum(contribution_margin)/count(*) AS night_margin_per_order
FROM economics_orders WHERE hour_band='night' GROUP BY city ORDER BY night_margin_per_order ASC LIMIT 1;
-- Q8: repeat rate among customers with >=1 night order.
WITH per_customer AS (
  SELECT customer_id, count(*) AS night_orders FROM since_launch WHERE hour_band='night' GROUP BY customer_id
)
SELECT 100.0*count(*) FILTER (WHERE night_orders>=2)/count(*) AS night_repeat_pct FROM per_customer;
-- Q9: refunded GMV as a percentage of GMV.
SELECT hour_band, 100.0*sum(refund_gmv)/sum(gmv) AS refund_rate_pct FROM since_launch GROUP BY hour_band;
-- Q10: number of duplicate order rows removed.
SELECT count(*)-count(DISTINCT order_id) AS duplicate_rows_removed FROM raw_orders;
-- Q11: raw rows whose timestamp was stamped UTC (Z suffix).
SELECT count(*) FILTER (WHERE right(created_at,1)='Z') AS raw_utc_rows FROM raw_orders;
-- Q12: night orders per assigned customer and relative lift. Zero-order assigned customers stay in denominator.
WITH users AS (
  SELECT a.customer_id, a.experiment_group, count(s.order_id) AS night_orders
  FROM raw_assignment a
  LEFT JOIN since_launch s ON s.customer_id=a.customer_id AND s.hour_band='night'
  GROUP BY 1,2
), grp AS (
  SELECT experiment_group, count(*) AS assigned_users, sum(night_orders) AS night_orders,
         avg(night_orders) AS night_orders_per_assigned_user
  FROM users GROUP BY experiment_group
)
SELECT g.experiment_group, g.assigned_users, g.night_orders, g.night_orders_per_assigned_user,
       100.0 * (f.night_orders_per_assigned_user / c.night_orders_per_assigned_user - 1) AS lift_pct
FROM grp g
CROSS JOIN (SELECT night_orders_per_assigned_user FROM grp WHERE experiment_group='free_delivery') f
CROSS JOIN (SELECT night_orders_per_assigned_user FROM grp WHERE experiment_group='control') c;
