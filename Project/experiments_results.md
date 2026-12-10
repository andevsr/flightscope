# FlightScope — Physical-Design Experiment Results

Data window: 2025-01-01 .. 2025-12-31 (7,001,619 flights).
Timing: best/median of 3 runs, wall clock, via Python.

## E1 — Composite index and column order

### E1a — Equality on origin AND date (single day)

**Question:** Flights from one origin on a specific day.

```sql
SELECT COUNT(*) AS n, ROUND(AVG(dep_delay),2) AS avg_dep_delay FROM flight WHERE origin = 'ATL' AND flight_date = '2025-02-15'
```

**Baseline (FK indexes only: idx_origin, idx_flight_date)** — best 11.3 ms (median 11.4 ms), 1 row(s)

```
-> Aggregate: avg(flight.dep_delay), count(0)  (cost=4757 rows=1) (actual time=12.5..12.5 rows=1 loops=1)
    -> Filter: ((flight.flight_date = DATE'2025-02-15') and (flight.origin = 'ATL'))  (cost=4316 rows=1914) (actual time=4.58..12.5 rows=705 loops=1)
        -> Intersect rows sorted by row ID  (cost=4316 rows=1914) (actual time=4.58..12.4 rows=705 loops=1)
            -> Index range scan on flight using idx_flight_date over (flight_date = '2025-02-15')  (cost=780e-6..22.4 rows=28710) (actual time=0.016..2.4 rows=16823 loops=1)
            -> Index range scan on flight using idx_origin over (origin = 'ATL')  (cost=0.00507..2308 rows=454756) (actual time=0.0139..7.93 rows=46522 loops=1)

```

**With INDEX(origin, flight_date)** — best 1.0 ms (median 1.4 ms), 1 row(s)

```
-> Aggregate: avg(flight.dep_delay), count(0)  (cost=932 rows=1) (actual time=0.664..0.664 rows=1 loops=1)
    -> Index lookup on flight using idx_origin_date (origin = 'ATL', flight_date = DATE'2025-02-15')  (cost=770 rows=705) (actual time=0.0688..0.633 rows=705 loops=1)

```

**With INDEX(flight_date, origin)** — best 0.8 ms (median 1.3 ms), 1 row(s)

```
-> Aggregate: avg(flight.dep_delay), count(0)  (cost=932 rows=1) (actual time=0.616..0.616 rows=1 loops=1)
    -> Index lookup on flight using idx_date_origin (flight_date = DATE'2025-02-15', origin = 'ATL')  (cost=770 rows=705) (actual time=0.0581..0.587 rows=705 loops=1)

```

### E1b — Equality on origin + a one-month date range

**Question:** Flights from one origin within a month.

```sql
SELECT COUNT(*) AS n, ROUND(AVG(dep_delay),2) AS avg_dep_delay FROM flight WHERE origin = 'ORD' AND flight_date BETWEEN '2025-02-01' AND '2025-02-28'
```

**Baseline (FK indexes only)** — best 417.7 ms (median 422.8 ms), 1 row(s)

```
-> Aggregate: avg(flight.dep_delay), count(0)  (cost=111922 rows=1) (actual time=420..420 rows=1 loops=1)
    -> Filter: (flight.flight_date between '2025-02-01' and '2025-02-28')  (cost=90482 rows=93052) (actual time=23..420 rows=19989 loops=1)
        -> Index lookup on flight using idx_origin (origin = 'ORD')  (cost=90482 rows=574612) (actual time=0.529..376 rows=327028 loops=1)

```

**With INDEX(origin, flight_date)** — best 27.4 ms (median 27.8 ms), 1 row(s)

```
-> Aggregate: avg(flight.dep_delay), count(0)  (cost=50505 rows=1) (actual time=27.7..27.7 rows=1 loops=1)
    -> Index range scan (Multi-Range Read) on flight using idx_origin_date over (origin = 'ORD' AND '2025-02-01' <= flight_date <= '2025-02-28'), with index condition: ((flight.origin = 'ORD') and (flight.flight_date between '2025-02-01' and '2025-02-28'))  (cost=41538 rows=38918) (actual time=9.92..26.8 rows=19989 loops=1)

```

**With INDEX(flight_date, origin)** — best 411.7 ms (median 417.3 ms), 1 row(s)

```
-> Aggregate: avg(flight.dep_delay), count(0)  (cost=110642 rows=1) (actual time=415..415 rows=1 loops=1)
    -> Filter: (flight.flight_date between '2025-02-01' and '2025-02-28')  (cost=89202 rows=93052) (actual time=25.3..414 rows=19989 loops=1)
        -> Index lookup on flight using idx_origin (origin = 'ORD')  (cost=89202 rows=574612) (actual time=0.618..370 rows=327028 loops=1)

```

## E2 — ORDER BY: filesort vs index-provided ordering

**Question:** The 50 most-delayed flights (departure delay > 0).

```sql
SELECT flight_id, dep_delay FROM flight WHERE dep_delay > 0 ORDER BY dep_delay DESC LIMIT 50
```

**Baseline (no index on dep_delay)** — best 1342.7 ms (median 1352.2 ms), 50 row(s)

```
-> Limit: 50 row(s)  (cost=707803 rows=50) (actual time=1594..1594 rows=50 loops=1)
    -> Sort: flight.dep_delay DESC, limit input to 50 row(s) per chunk  (cost=707803 rows=6.82e+6) (actual time=1594..1594 rows=50 loops=1)
        -> Filter: (flight.dep_delay > 0)  (cost=707803 rows=6.82e+6) (actual time=0.138..1486 rows=2.62e+6 loops=1)
            -> Table scan on flight  (cost=707803 rows=6.82e+6) (actual time=0.137..1283 rows=7e+6 loops=1)

```

**With INDEX(dep_delay)** — best 0.9 ms (median 0.9 ms), 50 row(s)

```
-> Limit: 50 row(s)  (cost=685036 rows=50) (actual time=0.0635..0.0695 rows=50 loops=1)
    -> Filter: (flight.dep_delay > 0)  (cost=685036 rows=3.41e+6) (actual time=0.0633..0.0677 rows=50 loops=1)
        -> Covering index range scan on flight using idx_dep_delay over (0 < dep_delay) (reverse)  (cost=685036 rows=3.41e+6) (actual time=0.063..0.0656 rows=50 loops=1)

```

## E3 — Join access path (flight -> airport)

**Question:** Total flights by origin city for March 2025.

```sql
SELECT ap.city, COUNT(*) AS flights FROM flight f JOIN airport ap ON ap.airport_code = f.origin WHERE f.flight_date BETWEEN '2025-03-01' AND '2025-03-31' GROUP BY ap.city ORDER BY flights DESC LIMIT 10
```

**Default plan (FK index on origin)** — best 2673.2 ms (median 2739.6 ms), 10 row(s)

```
-> Limit: 10 row(s)  (actual time=2894..2894 rows=10 loops=1)
    -> Sort: flights DESC, limit input to 10 row(s) per chunk  (actual time=2894..2894 rows=10 loops=1)
        -> Table scan on <temporary>  (actual time=2894..2894 rows=326 loops=1)
            -> Aggregate using temporary table  (actual time=2894..2894 rows=326 loops=1)
                -> Nested loop inner join  (cost=2.03e+6 rows=1.2e+6) (actual time=354..2762 rows=600872 loops=1)
                    -> Filter: (f.flight_date between '2025-03-01' and '2025-03-31')  (cost=708193 rows=1.2e+6) (actual time=354..2421 rows=600872 loops=1)
                        -> Table scan on f  (cost=708193 rows=6.82e+6) (actual time=0.225..1463 rows=7e+6 loops=1)
                    -> Single-row index lookup on ap using PRIMARY (airport_code = f.origin)  (cost=1 rows=1) (actual time=459e-6..478e-6 rows=1 loops=600872)

```

## E4 — Selectivity sweep on dep_delay

**Question:** How many flights exceed a delay threshold? As the threshold rises, fewer rows qualify.

```sql
SELECT COUNT(*) FROM flight WHERE dep_delay > %s
```

### Baseline (no index on dep_delay)

- threshold `> 1`: 1216.8 ms
- threshold `> 5`: 1210.6 ms
- threshold `> 15`: 1185.5 ms
- threshold `> 60`: 1219.2 ms
- threshold `> 180`: 1208.0 ms
- threshold `> 600`: 1213.7 ms

### With INDEX(dep_delay)

- threshold `> 1`: 223.2 ms
- threshold `> 5`: 185.3 ms
- threshold `> 15`: 130.3 ms
- threshold `> 60`: 49.4 ms
- threshold `> 180`: 10.0 ms
- threshold `> 600`: 1.1 ms

### Plan at a highly selective threshold (> 600)

```
-> Aggregate: count(0)  (cost=8050 rows=1) (actual time=1.63..1.63 rows=1 loops=1)
    -> Filter: (flight.dep_delay > 600)  (cost=3747 rows=18672) (actual time=0.0284..1.41 rows=10321 loops=1)
        -> Covering index range scan on flight using idx_dep_delay over (600 < dep_delay)  (cost=3747 rows=18672) (actual time=0.0281..0.985 rows=10321 loops=1)

```

### Plan at a low-selectivity threshold (> 1)

```
-> Aggregate: count(0)  (cost=1.47e+6 rows=1) (actual time=359..359 rows=1 loops=1)
    -> Filter: (flight.dep_delay > 1)  (cost=684309 rows=3.41e+6) (actual time=0.0274..311 rows=2.48e+6 loops=1)
        -> Covering index range scan on flight using idx_dep_delay over (1 < dep_delay)  (cost=684309 rows=3.41e+6) (actual time=0.0273..218 rows=2.48e+6 loops=1)

```

## E5 — Covering index for an aggregate query

**Question:** Flights per origin airport for the full year.

```sql
SELECT origin, COUNT(*) AS flights FROM flight WHERE flight_date BETWEEN '2025-01-01' AND '2025-12-31' GROUP BY origin ORDER BY flights DESC
```

**Baseline (separate single-column indexes)** — best 12369.7 ms (median 12411.6 ms), 352 row(s)

```
-> Sort: flights DESC  (actual time=12471..12471 rows=352 loops=1)
    -> Stream results  (cost=1.5e+6 rows=343) (actual time=5.92..12471 rows=352 loops=1)
        -> Group aggregate: count(0)  (cost=1.5e+6 rows=343) (actual time=5.92..12470 rows=352 loops=1)
            -> Filter: (flight.flight_date between '2025-01-01' and '2025-12-31')  (cost=709399 rows=3.41e+6) (actual time=1.78..12163 rows=7e+6 loops=1)
                -> Index scan on flight using idx_origin  (cost=709399 rows=6.82e+6) (actual time=1.78..11119 rows=7e+6 loops=1)

```

**With covering INDEX(flight_date, origin)** — best 3056.8 ms (median 3091.7 ms), 352 row(s)

```
-> Sort: flights DESC  (actual time=3345..3345 rows=352 loops=1)
    -> Table scan on <temporary>  (actual time=3345..3345 rows=352 loops=1)
        -> Aggregate using temporary table  (actual time=3345..3345 rows=352 loops=1)
            -> Filter: (flight.flight_date between '2025-01-01' and '2025-12-31')  (cost=687787 rows=3.41e+6) (actual time=0.0707..1989 rows=7e+6 loops=1)
                -> Covering index range scan on flight using idx_date_origin over ('2025-01-01' <= flight_date <= '2025-12-31')  (cost=687787 rows=3.41e+6) (actual time=0.07..944 rows=7e+6 loops=1)

```
