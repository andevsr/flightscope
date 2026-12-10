# FlightScope — Workload Results (Q1–Q7)

Data: BTS Reporting Carrier On-Time Performance, 2025-01-01 .. 2025-12-31 (7,001,619 flights).

## Headline numbers

- Total flights: **7,001,619**
- Cancellations: **102,876**
- On-time arrivals: **77.48%**
- Average departure delay: **13.51 min**

## Q1 — How does on-time performance vary by carrier?

*Operations:* filter, join (flight -> airline), aggregation, GROUP BY, ORDER BY

**Answer:** Hawaiian leads at 82.6% on-time while Frontier trails at 72.0%; rates span roughly 72-83%, with budget/regional carriers at the bottom.

```sql
SELECT f.reporting_airline AS carrier, a.name AS airline,
       COUNT(*) AS flights,
       ROUND(AVG(f.dep_delay), 2) AS avg_dep_delay,
       ROUND(100 * SUM(f.arr_delay < 15) / COUNT(*), 2) AS pct_on_time
FROM flight f
JOIN airline a ON a.carrier_code = f.reporting_airline
WHERE f.flight_date BETWEEN '2025-01-01' AND '2025-12-31' AND f.cancelled = 0
GROUP BY f.reporting_airline, a.name
ORDER BY pct_on_time DESC
```

| carrier | airline | flights | avg_dep_delay | pct_on_time |
|---|---|---|---|---|
| HA | Hawaiian Airlines | 79424 | 7.84 | 82.63 |
| DL | Delta Air Lines | 1015218 | 11.58 | 79.99 |
| OO | SkyWest Airlines | 827978 | 12.66 | 79.01 |
| MQ | Envoy Air | 292609 | 9.26 | 78.75 |
| NK | Spirit Airlines | 191588 | 12.84 | 78.43 |
| WN | Southwest Airlines | 1380086 | 12.81 | 78.42 |
| YX | Republic Airways | 334738 | 9.88 | 78.33 |
| UA | United Airlines | 788744 | 12.21 | 78.3 |
| AS | Alaska Airlines | 242614 | 8.2 | 76.68 |
| G4 | Allegiant Air | 130284 | 15.3 | 74.81 |
| AA | American Airlines | 955974 | 18.95 | 74.05 |
| B6 | JetBlue Airways | 227588 | 16.5 | 73.56 |
| OH | PSA Airlines | 237341 | 20.81 | 72.27 |
| F9 | Frontier Airlines | 194557 | 19.38 | 71.95 |

## Q2 — Which routes are the busiest, and how delayed are they?

*Operations:* filter, aggregation, GROUP BY, ORDER BY, LIMIT

**Answer:** ORD-LGA is the busiest route (11,244 flights) and heavily delayed (21.4 min average); HNL-OGG carries similar volume but only 2.1 min.

```sql
SELECT f.origin, f.dest, COUNT(*) AS flights,
       ROUND(AVG(f.dep_delay), 2) AS avg_dep_delay,
       ROUND(AVG(f.distance), 1) AS avg_distance_mi
FROM flight f
WHERE f.flight_date BETWEEN '2025-01-01' AND '2025-12-31' AND f.cancelled = 0
GROUP BY f.origin, f.dest
ORDER BY flights DESC
LIMIT 15
```

| origin | dest | flights | avg_dep_delay | avg_distance_mi |
|---|---|---|---|---|
| ORD | LGA | 11244 | 21.38 | 733 |
| LGA | ORD | 11232 | 18.94 | 733 |
| SFO | LAX | 10799 | 10.94 | 337 |
| LAX | SFO | 10794 | 11.14 | 337 |
| HNL | OGG | 10610 | 2.13 | 100.5 |
| OGG | HNL | 10596 | 2.19 | 100.5 |
| JFK | LAX | 10175 | 11.64 | 2475 |
| LAX | JFK | 10165 | 15.5 | 2475 |
| PHX | DEN | 9010 | 13.86 | 602 |
| DEN | PHX | 8932 | 16.88 | 602 |
| BOS | DCA | 8844 | 14.31 | 399 |
| DCA | BOS | 8832 | 17.21 | 399 |
| LAS | LAX | 8724 | 11.06 | 236 |
| LAX | LAS | 8692 | 11.9 | 236 |
| ATL | MCO | 8051 | 21.31 | 404 |

## Q3 — What are the dominant delay causes by airport?

*Operations:* multi-table join, aggregation, GROUP BY

**Answer:** Dallas/Fort Worth, Chicago O'Hare and Denver dominate delay minutes; Late Aircraft and Carrier are the largest causes overall.

```sql
SELECT f.origin, ap.city, dct.description AS cause,
       SUM(fdc.delay_minutes) AS total_minutes,
       COUNT(DISTINCT fdc.flight_id) AS affected_flights
FROM flight_delay_cause fdc
JOIN flight f ON f.flight_id = fdc.flight_id
JOIN delay_cause_type dct ON dct.cause_code = fdc.cause_code
JOIN airport ap ON ap.airport_code = f.origin
WHERE f.flight_date BETWEEN '2025-01-01' AND '2025-12-31'
GROUP BY f.origin, ap.city, dct.description
ORDER BY total_minutes DESC
LIMIT 20
```

| origin | city | cause | total_minutes | affected_flights |
|---|---|---|---|---|
| DFW | Dallas/Fort Worth, TX | Late Aircraft | 2874449 | 49509 |
| ORD | Chicago, IL | Late Aircraft | 2563897 | 38885 |
| DEN | Denver, CO | Late Aircraft | 2445081 | 43149 |
| ATL | Atlanta, GA | Carrier | 2118004 | 46594 |
| ORD | Chicago, IL | Carrier | 1961817 | 44552 |
| DFW | Dallas/Fort Worth, TX | Carrier | 1946019 | 52512 |
| DEN | Denver, CO | Carrier | 1666582 | 46646 |
| CLT | Charlotte, NC | Late Aircraft | 1489689 | 26660 |
| ATL | Atlanta, GA | Late Aircraft | 1454259 | 29682 |
| DCA | Washington, DC | Late Aircraft | 1434581 | 22606 |
| ORD | Chicago, IL | National Air System | 1358695 | 45756 |
| MCO | Orlando, FL | Late Aircraft | 1160690 | 20710 |
| LGA | New York, NY | Late Aircraft | 1107772 | 17793 |
| ATL | Atlanta, GA | National Air System | 1077146 | 38184 |
| PHX | Phoenix, AZ | Late Aircraft | 1045348 | 21683 |
| DEN | Denver, CO | National Air System | 1043665 | 38491 |
| LAS | Las Vegas, NV | Late Aircraft | 1021468 | 21656 |
| DFW | Dallas/Fort Worth, TX | National Air System | 1007149 | 41707 |
| EWR | Newark, NJ | Late Aircraft | 1005966 | 13979 |
| BOS | Boston, MA | Late Aircraft | 1002708 | 16912 |

## Q4 — How do delays trend month by month across the year?

*Operations:* join (flight -> date_dim), aggregation, GROUP BY, ORDER BY

**Answer:** Delays peak in July (21.4 min avg, 28.6% delayed >=15 min) and again in December (18.3 min); September is the calmest (8.1 min, 16.5%).

```sql
SELECT d.year, d.month, COUNT(*) AS flights,
       ROUND(AVG(f.dep_delay), 2) AS avg_dep_delay,
       ROUND(100 * SUM(f.dep_delay >= 15) / COUNT(*), 2) AS pct_delayed_15
FROM flight f
JOIN date_dim d ON d.flight_date = f.flight_date
WHERE f.cancelled = 0
GROUP BY d.year, d.month
ORDER BY d.year, d.month
```

| year | month | flights | avg_dep_delay | pct_delayed_15 |
|---|---|---|---|---|
| 2025 | 1 | 523435 | 10.28 | 18.23 |
| 2025 | 2 | 497479 | 11.66 | 19.63 |
| 2025 | 3 | 593949 | 11.19 | 19.16 |
| 2025 | 4 | 579036 | 10.37 | 18.7 |
| 2025 | 5 | 599304 | 14.16 | 22.49 |
| 2025 | 6 | 601839 | 19.22 | 27.44 |
| 2025 | 7 | 615955 | 21.42 | 28.56 |
| 2025 | 8 | 595895 | 14.22 | 22.34 |
| 2025 | 9 | 559553 | 8.11 | 16.49 |
| 2025 | 10 | 602640 | 10.24 | 19.59 |
| 2025 | 11 | 556355 | 11.64 | 19.9 |
| 2025 | 12 | 573303 | 18.26 | 26.86 |

## Q5 — Which airports have the worst delay rate (min. volume 5,000)?

*Operations:* filter, join, aggregation, GROUP BY, HAVING, ORDER BY

**Answer:** Aspen (ASE) has the highest delay rate at 33.6% among airports with 5,000+ flights, followed by Sanford (SFB) and Dallas/Fort Worth (DFW).

```sql
SELECT f.origin, ap.city, ap.state, COUNT(*) AS flights,
       ROUND(100 * SUM(f.dep_delay >= 15) / COUNT(*), 2) AS pct_dep_delayed_15
FROM flight f
JOIN airport ap ON ap.airport_code = f.origin
WHERE f.flight_date BETWEEN '2025-01-01' AND '2025-12-31' AND f.cancelled = 0
GROUP BY f.origin, ap.city, ap.state
HAVING COUNT(*) >= 5000
ORDER BY pct_dep_delayed_15 DESC
LIMIT 15
```

| origin | city | state | flights | pct_dep_delayed_15 |
|---|---|---|---|---|
| ASE | Aspen, CO | CO | 7242 | 33.58 |
| SFB | Sanford, FL | FL | 10449 | 28.71 |
| DFW | Dallas/Fort Worth, TX | TX | 307148 | 28.58 |
| DAL | Dallas, TX | TX | 70315 | 27.16 |
| PBI | West Palm Beach/Palm Beach, FL | FL | 30308 | 26.38 |
| BWI | Baltimore, MD | MD | 94808 | 25.7 |
| DEN | Denver, CO | CO | 315242 | 25.57 |
| DCA | Washington, DC | VA | 137005 | 25.52 |
| MIA | Miami, FL | FL | 110488 | 25.26 |
| ORD | Chicago, IL | IL | 321372 | 25.04 |
| FLL | Fort Lauderdale, FL | FL | 86493 | 24.94 |
| MCO | Orlando, FL | FL | 158380 | 24.45 |
| MDW | Chicago, IL | IL | 73218 | 24.43 |
| BNA | Nashville, TN | TN | 103895 | 24.38 |
| CHA | Chattanooga, TN | TN | 5010 | 24.27 |

## Q6 — How does time of day affect departure delays?

*Operations:* filter, bucketing, aggregation, GROUP BY, ORDER BY

**Answer:** Departure delays climb steadily through the day, from ~3.6 min at 6 AM to ~22.8 min at 8 PM, consistent with delay accumulation.

```sql
SELECT MOD(FLOOR(f.crs_dep_time / 100), 24) AS dep_hour, COUNT(*) AS flights,
       ROUND(AVG(f.dep_delay), 2) AS avg_dep_delay,
       ROUND(100 * SUM(f.dep_delay >= 15) / COUNT(*), 2) AS pct_delayed_15
FROM flight f
WHERE f.cancelled = 0 AND f.crs_dep_time IS NOT NULL
GROUP BY dep_hour
ORDER BY dep_hour
```

| dep_hour | flights | avg_dep_delay | pct_delayed_15 |
|---|---|---|---|
| 0 | 11098 | 10.51 | 20.06 |
| 1 | 3397 | 10.38 | 19.55 |
| 2 | 1299 | 10.42 | 21.71 |
| 3 | 732 | 13.36 | 21.31 |
| 4 | 298 | 3.21 | 14.09 |
| 5 | 195255 | 4.36 | 7.42 |
| 6 | 475616 | 3.61 | 7.75 |
| 7 | 502420 | 4.4 | 9.81 |
| 8 | 480063 | 5.55 | 11.9 |
| 9 | 391722 | 7.02 | 14.47 |
| 10 | 428568 | 8.65 | 16.76 |
| 11 | 433243 | 10.45 | 19.13 |
| 12 | 409606 | 12.34 | 21.02 |
| 13 | 412564 | 13.49 | 22.54 |
| 14 | 398999 | 16.31 | 25.45 |
| 15 | 396449 | 17.78 | 27.61 |
| 16 | 396250 | 19.16 | 28.83 |
| 17 | 433509 | 21.13 | 30.33 |
| 18 | 409983 | 22.12 | 31.93 |
| 19 | 374385 | 23.46 | 33.58 |
| 20 | 304563 | 22.83 | 33.66 |
| 21 | 229702 | 21.34 | 31.19 |
| 22 | 153381 | 21.32 | 31.05 |
| 23 | 55641 | 12.47 | 22.14 |

## Q7 — Which airports experience the most cancellations, and why?

*Operations:* join (flight -> cancellation_code), filter, aggregation, GROUP BY

**Answer:** Weather dominates cancellations; Dallas/Fort Worth (7,128), Chicago O'Hare (3,933) and Washington National (3,398) lead.

```sql
SELECT f.origin, cc.description AS reason, COUNT(*) AS cancellations
FROM flight f
JOIN cancellation_code cc ON cc.code = f.cancellation_code
WHERE f.cancelled = 1
GROUP BY f.origin, cc.description
ORDER BY cancellations DESC
LIMIT 20
```

| origin | reason | cancellations |
|---|---|---|
| DFW | Weather | 7128 |
| ORD | Weather | 3933 |
| DCA | Weather | 3398 |
| CLT | Weather | 2638 |
| ATL | Weather | 2411 |
| LGA | Weather | 2072 |
| ATL | Carrier | 1866 |
| EWR | Weather | 1529 |
| DEN | Weather | 1451 |
| LGA | National Air System | 1450 |
| PHL | Weather | 1423 |
| ORD | National Air System | 1198 |
| IAH | Weather | 1147 |
| EWR | National Air System | 1137 |
| DCA | National Air System | 1108 |
| DCA | Carrier | 977 |
| MIA | Weather | 973 |
| BOS | National Air System | 959 |
| BOS | Weather | 950 |
| JFK | Weather | 949 |
