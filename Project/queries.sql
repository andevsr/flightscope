-- ============================================================
-- FlightScope query workload (Q1-Q7)
-- Each query answers a real application question.
-- Data window: 2025-01-01 .. 2025-12-31
-- ============================================================

-- Q1. How does on-time performance vary by carrier?
--     Operations: filter, join (flight -> airline), aggregation, GROUP BY, ORDER BY
SELECT f.reporting_airline,
       a.name AS airline,
       COUNT(*)                                   AS flights,
       ROUND(AVG(f.dep_delay), 2)                 AS avg_dep_delay,
       ROUND(100 * SUM(f.arr_delay < 15) / COUNT(*), 2) AS pct_on_time
FROM flight f
JOIN airline a ON a.carrier_code = f.reporting_airline
WHERE f.flight_date BETWEEN '2025-01-01' AND '2025-12-31'
  AND f.cancelled = 0
GROUP BY f.reporting_airline, a.name
ORDER BY pct_on_time DESC;


-- Q2. Which routes are the busiest, and how delayed are they?
--     Operations: filter, aggregation, GROUP BY, ORDER BY, LIMIT
SELECT f.origin,
       f.dest,
       COUNT(*)                AS flights,
       ROUND(AVG(f.dep_delay), 2) AS avg_dep_delay,
       ROUND(AVG(f.distance), 1)  AS avg_distance_mi
FROM flight f
WHERE f.flight_date BETWEEN '2025-01-01' AND '2025-12-31'
  AND f.cancelled = 0
GROUP BY f.origin, f.dest
ORDER BY flights DESC
LIMIT 15;


-- Q3. What are the dominant delay causes by airport?
--     Operations: multi-table join (delay cause -> flight -> type), aggregation, GROUP BY
SELECT f.origin,
       ap.city,
       dct.description                    AS cause,
       SUM(fdc.delay_minutes)             AS total_minutes,
       COUNT(DISTINCT fdc.flight_id)      AS affected_flights
FROM flight_delay_cause fdc
JOIN flight f           ON f.flight_id = fdc.flight_id
JOIN delay_cause_type dct ON dct.cause_code = fdc.cause_code
JOIN airport ap         ON ap.airport_code = f.origin
WHERE f.flight_date BETWEEN '2025-01-01' AND '2025-12-31'
GROUP BY f.origin, ap.city, dct.description
ORDER BY total_minutes DESC
LIMIT 20;


-- Q4. How do delays trend month by month?
--     Operations: join (flight -> date_dim), aggregation, GROUP BY, ORDER BY
SELECT d.year,
       d.month,
       COUNT(*)                                     AS flights,
       ROUND(AVG(f.dep_delay), 2)                   AS avg_dep_delay,
       ROUND(100 * SUM(f.dep_delay >= 15) / COUNT(*), 2) AS pct_delayed_15
FROM flight f
JOIN date_dim d ON d.flight_date = f.flight_date
WHERE f.cancelled = 0
GROUP BY d.year, d.month
ORDER BY d.year, d.month;


-- Q5. Which airports have the worst delay rate (min. flight volume)?
--     Operations: filter, join, aggregation, GROUP BY, HAVING, ORDER BY
SELECT f.origin,
       ap.city,
       ap.state,
       COUNT(*)                                     AS flights,
       ROUND(100 * SUM(f.dep_delay >= 15) / COUNT(*), 2) AS pct_dep_delayed_15
FROM flight f
JOIN airport ap ON ap.airport_code = f.origin
WHERE f.flight_date BETWEEN '2025-01-01' AND '2025-12-31'
  AND f.cancelled = 0
GROUP BY f.origin, ap.city, ap.state
HAVING COUNT(*) >= 5000
ORDER BY pct_dep_delayed_15 DESC
LIMIT 15;


-- Q6. How does time of day affect departure delays?
--     Operations: filter, bucketing, aggregation, GROUP BY, ORDER BY
SELECT MOD(FLOOR(f.crs_dep_time / 100), 24)  AS dep_hour,
       COUNT(*)                                    AS flights,
       ROUND(AVG(f.dep_delay), 2)                  AS avg_dep_delay,
       ROUND(100 * SUM(f.dep_delay >= 15) / COUNT(*), 2) AS pct_delayed_15
FROM flight f
WHERE f.cancelled = 0
  AND f.crs_dep_time IS NOT NULL
GROUP BY dep_hour
ORDER BY dep_hour;


-- Q7. Which airports suffer the most cancellations, and why?
--     Operations: join (flight -> cancellation_code), filter, aggregation, GROUP BY
SELECT f.origin,
       cc.description              AS reason,
       COUNT(*)                    AS cancellations
FROM flight f
JOIN cancellation_code cc ON cc.code = f.cancellation_code
WHERE f.cancelled = 1
GROUP BY f.origin, cc.description
ORDER BY cancellations DESC
LIMIT 20;
