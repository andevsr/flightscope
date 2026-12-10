# FlightScope — Demo Script (Tue Nov 24, 2026)

Mapped to the Phase II demo rubric (A–H). The demo must show a **working system**, not slides.

## Pre-demo checklist (do this ~30 min before)

```bash
# 1. MySQL is up
mysqladmin -u root ping

# 2. Data is loaded (should print 7,001,619)
mysql -u root -N -e "SELECT COUNT(*) FROM flightscope.flight"

# 3. Start the UI (leave this terminal running)
.venv/bin/streamlit run app.py
# open http://localhost:8501

# 4. Have these terminals/tabs ready
#    - one shell in the project directory
#    - one MySQL session: mysql -u root flightscope
```

If the DB looks wrong, rebuild it (takes a few minutes):

```bash
.venv/bin/python ingest.py --year 2025 --months 1 2 3 4 5 6 7 8 9 10 11 12
```

---

## A. Data acquisition (≈2 min)

- Source: **BTS Reporting Carrier On-Time Performance**, public monthly CSV zips.
- Show the pipeline in `ingest.py`:
  1. `ensure_zip` / `extract_csv` — download and unzip monthly archives.
  2. Pass 1 — collect dimensions (airlines, airports, aircraft, dates).
  3. `write_csv` + `LOAD DATA LOCAL INFILE` — bulk load dimensions.
  4. Pass 2 — stream 7M rows into `flights.csv` and `delay_causes.csv`, then load.
- Show the run summary (flights, delay causes, airports, date range).
- Mention enrichment: OpenFlights `airports.dat` for coordinates.

**Talking point:** the process is reproducible — one command rebuilds the database.

```bash
.venv/bin/python ingest.py --year 2025 --months 1 2 3 4 5 6 7 8 9 10 11 12
```

## B. Database (≈2 min)

- Open `schema.sql`.
- Show the star-style model: `FLIGHT` fact + dimensions + normalized
  `FLIGHT_DELAY_CAUSE`.
- Emphasize design decisions:
  - `AIRPORT` used twice (origin / destination FKs).
  - Five wide BTS delay-cause columns normalized into rows.
  - `DATE_DIM` for grouping/ordering.
- Show live counts:

```sql
SHOW TABLES;
SELECT COUNT(*) FROM flight;
SELECT COUNT(*) FROM flight_delay_cause;
SELECT COUNT(*) FROM airport;
SELECT COUNT(*) FROM airline;
```

## C. Query workload (≈5 min)

Run from the UI tabs or `queries.sql`. For each, **state the application question first**.

| Tab | Question | Operations |
|---|---|---|
| By carrier | Which airlines are most on-time? | join, GROUP BY, aggregate |
| Routes | Busiest routes and their delays? | GROUP BY, ORDER BY |
| Delay causes | Which causes dominate? | join, GROUP BY |
| Monthly trend | How do delays change by month? | join, GROUP BY |
| Airports | Worst delay rate (min volume)? | HAVING |
| Time of day | How does departure hour affect delays? | bucketing, ORDER BY |
| Cancellations | Where and why are flights cancelled? | join, GROUP BY |

**Killer demo moment:** the "Time of day" chart — delays climb steadily from ~6 AM
to ~8 PM. Good story: delay accumulates through the day (late aircraft effect).

## D. Physical-design experiment (≈5 min)

Run one before/after live. **E1a (composite index)** is the clearest:

```sql
-- Baseline: two single-column indexes (from FKs)
EXPLAIN ANALYZE
SELECT COUNT(*), AVG(dep_delay) FROM flight
WHERE origin = 'ATL' AND flight_date = '2025-02-15';
-- ~11 ms, index merge / intersect

CREATE INDEX idx_origin_date ON flight (origin, flight_date);

EXPLAIN ANALYZE
SELECT COUNT(*), AVG(dep_delay) FROM flight
WHERE origin = 'ATL' AND flight_date = '2025-02-15';
-- ~1 ms, single composite index lookup

DROP INDEX idx_origin_date ON flight;
```

Then show **E1b** (equality + a one-month range): `INDEX(origin, flight_date)`
drops the query from **~418 ms to ~27 ms**, while the reverse order
`INDEX(flight_date, origin)` stays at **~412 ms**. This is the clearest
**column-order** lesson: put the equality column first, the range column second.

All numbers and plans are in `experiments_results.md`.

## E. Query processing (≈5 min)

Pick two:

1. **Sorting (E2).** `ORDER BY dep_delay DESC LIMIT 50`:
   - baseline: table scan + `Sort` (filesort) — ~1,343 ms
   - with `INDEX(dep_delay)`: reverse covering index range scan — ~0.9 ms
   - Explain: internal sorting vs index-provided ordering; why only 50 rows are read.

2. **Selectivity (E4).** `WHERE dep_delay > X` for rising X:
   - without index: ~1,210 ms flat (full scan regardless of threshold)
   - with index: 223 ms → 1.1 ms as X rises
   - Explain: predicate selectivity and why the optimizer may avoid an index when
     many rows qualify.

3. **Join (E3).** `flight` ⋈ `airport`:
   - plan shows a nested-loop join driven by `airport` with `idx_origin` lookups (~2.7 s).
   - Discuss relation sizes and why the optimizer chose nested loop vs. hash join.

## F. NoSQL component

- Not implemented yet (MongoDB not installed). For a **solo** project this is optional.
- If asked: describe the planned modest component (OpenSky flight-state documents in
  MongoDB) and how the document model contrasts with the normalized schema.

## G. Team understanding

- Solo project: you built and understand every part.

## H. Readiness

- Data loaded, all 7 queries work, experiments reproduce, UI live from MySQL.

---

## Command cheat sheet

```bash
# counts
mysql -u root flightscope -e "SELECT COUNT(*) FROM flight;"

# run all workload queries
mysql -u root flightscope -t < queries.sql

# regenerate experiment report
.venv/bin/python run_experiments.py

# regenerate workload results (Q1-Q7)
.venv/bin/python run_workload.py

# start UI
.venv/bin/streamlit run app.py
```

## If something breaks

| Symptom | Fix |
|---|---|
| `Can't connect to MySQL` | `brew services start mysql`, then `mysqladmin -u root ping` |
| `local_infile` errors | `mysql -u root -e "SET GLOBAL local_infile=1"` |
| Empty UI tables | check the date-range filter; widen it |
| DB missing/garbled | re-run `ingest.py --year 2025 --months 1 2 3` |
