# 12 Business Questions - Answers and SQL

## Q1. Delivered orders after cleaning (all 16 weeks)

**Answer:** 316,981  
**SQL:** `SELECT COUNT(*) FROM delivered_orders;`

## Q2. Net GMV by city since launch (ranked)

**Answer:** Bengaluru: INR 32,123,771.74; Mumbai: INR 29,164,027.49; Gurugram: INR 17,017,372.66; Hyderabad: INR 16,815,852.52  
**SQL:** `SELECT city, SUM(net_gmv) AS net_gmv FROM since_launch GROUP BY city ORDER BY net_gmv DESC;`

## Q3. Night-order share since launch

**Answer:** 16.89% (29,343 of 173,726)  
**SQL:** `SELECT 100.0 * COUNT(*) FILTER (WHERE hour_band='night') / COUNT(*) FROM since_launch;`

## Q4. Average GMV / AOV: night vs day

**Answer:** Night INR 475.08; Day INR 575.30  
**SQL:** `SELECT hour_band, AVG(gmv) AS aov FROM since_launch GROUP BY hour_band;`

## Q5. On-time delivery: night vs day

**Answer:** Night 80.31%; Day 66.58%  
**SQL:** `SELECT hour_band, 100.0*AVG(CASE WHEN on_time THEN 1.0 ELSE 0.0 END) FROM since_launch GROUP BY hour_band;`

## Q6. Contribution margin per order: night vs day

**Answer:** Night INR -21.52; Day INR 97.17  
**SQL:** `SELECT hour_band, SUM(contribution_margin)/COUNT(*) FROM economics_orders GROUP BY hour_band;`

## Q7. City with most negative night contribution margin / order

**Answer:** Hyderabad: INR -52.14 per night order  
**SQL:** `SELECT city, SUM(contribution_margin)/COUNT(*) AS margin_per_order FROM economics_orders WHERE hour_band='night' GROUP BY city ORDER BY margin_per_order LIMIT 1;`

## Q8. Night repeat rate

**Answer:** 85.72% (7,687 of 8,968 night customers)  
**SQL:** `WITH c AS (SELECT customer_id, COUNT(*) n FROM since_launch WHERE hour_band='night' GROUP BY 1) SELECT 100.0*COUNT(*) FILTER (WHERE n>=2)/COUNT(*) FROM c;`

## Q9. Refunded GMV as % of GMV: night vs day

**Answer:** Night 2.72%; Day 1.81%  
**SQL:** `SELECT hour_band, 100.0*SUM(refund_gmv)/SUM(gmv) FROM since_launch GROUP BY hour_band;`

## Q10. Duplicate order rows removed

**Answer:** 3,702  
**SQL:** `SELECT COUNT(*)-COUNT(DISTINCT order_id) FROM raw_orders;`

## Q11. Raw rows stamped in UTC

**Answer:** 102,224  
**SQL:** `SELECT COUNT(*) FILTER (WHERE RIGHT(created_at,1)='Z') FROM raw_orders;`

## Q12. Night orders per assigned user: free delivery vs control

**Answer:** Free 0.747; Control 0.650; Lift 14.85%  
**SQL:** `WITH u AS (SELECT a.customer_id,a.experiment_group,COUNT(s.order_id) n FROM raw_assignment a LEFT JOIN since_launch s ON s.customer_id=a.customer_id AND s.hour_band='night' GROUP BY 1,2), g AS (SELECT experiment_group,COUNT(*) assigned_users,SUM(n) night_orders,AVG(n) night_orders_per_assigned_user FROM u GROUP BY 1) SELECT g.*,100.0*(f.night_orders_per_assigned_user/c.night_orders_per_assigned_user-1) AS lift_pct FROM g CROSS JOIN (SELECT night_orders_per_assigned_user FROM g WHERE experiment_group='free_delivery') f CROSS JOIN (SELECT night_orders_per_assigned_user FROM g WHERE experiment_group='control') c;`

