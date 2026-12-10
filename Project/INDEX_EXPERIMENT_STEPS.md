# FlightScope — Index Experiment Steps

Step-by-step instructions for the physical-design experiment (demo Part D) and the
query-processing demonstration (demo Part E). Every command has been run against the
live full-year database.

For the longer demo narration, see `DEMO_PART_D_E.md`.

> Times are in **milliseconds**. Absolute values vary with cache state; compare plan
> shape and order of magnitude, not exact numbers.

---

## 0. Pre-flight

Connect:

```bash
mysql -u root flightscope
```

Check that only the production indexes exist:

```sql
SELECT index_name,
       GROUP_CONCAT(column_name ORDER BY seq_in_index) AS cols
FROM information_schema.statistics
WHERE table_schema = 'flightscope' AND table_name = 'flight'
GROUP BY index_name
ORDER BY index_name;
```

Expected — exactly these 7:

```text
PRIMARY            flight_id
idx_flight_date    flight_date
idx_airline        reporting_airline
idx_origin         origin
idx_dest           dest
fk_flight_tail     tail_number
fk_flight_cancel   cancellation_code
```

If `idx_origin_date`, `idx_date_origin`, or `idx_dep_delay` appear, remove them first
(see “Safe reset” below). **Never** drop the 7 above — several back foreign keys.

Sanity check:

```sql
SELECT COUNT(*) FROM flight;   -- 7,001,619
```

---

# Part D — Physical-design experiment (E1b: column order)

**Goal:** show a plan and timing before/after an index change, and demonstrate why
column order matters.

### D1 — Baseline (no composite index)

```sql
EXPLAIN ANALYZE
SELECT COUNT(*) AS n, ROUND(AVG(dep_delay), 2) AS avg_dep_delay
FROM flight
WHERE origin = 'ORD'
  AND flight_date BETWEEN '2025-02-01' AND '2025-02-28';
```

Expected: `Index lookup on flight using idx_origin` — reads all ORD rows (~327k), then
filters by date. **~400–700 ms.**

### D2 — Add the composite index (equality column first)

```sql
CREATE INDEX idx_origin_date ON flight (origin, flight_date);
```

Wait for completion (a few seconds on 7M rows — do not Ctrl-C). Re-run the query:

```sql
EXPLAIN ANALYZE
SELECT COUNT(*) AS n, ROUND(AVG(dep_delay), 2) AS avg_dep_delay
FROM flight
WHERE origin = 'ORD'
  AND flight_date BETWEEN '2025-02-01' AND '2025-02-28';
```

Expected: `Index lookup on flight using idx_origin_date (origin = 'ORD', flight_date
between ...)` — reads only the February slice (~20k rows). **~30 ms.**

### D3 — Change the column order (range column first)

```sql
DROP INDEX idx_origin_date ON flight;
CREATE INDEX idx_date_origin ON flight (flight_date, origin);
```

Re-run the same query:

```sql
EXPLAIN ANALYZE
SELECT COUNT(*) AS n, ROUND(AVG(dep_delay), 2) AS avg_dep_delay
FROM flight
WHERE origin = 'ORD'
  AND flight_date BETWEEN '2025-02-01' AND '2025-02-28';
```

Expected: back to roughly baseline (**~400–650 ms**). The leading column is the range
column, so MySQL cannot seek on `origin`.

### D4 — Clean up

```sql
DROP INDEX idx_date_origin ON flight;
```

Verify the index list is back to the 7 baseline indexes.

---

# Part E — Query processing (E2: sorting)

**Goal:** show explicit sorting vs index-provided ordering.

### E1 — Baseline (no index on `dep_delay`)

```sql
EXPLAIN ANALYZE
SELECT flight_id, dep_delay
FROM flight
WHERE dep_delay > 0
ORDER BY dep_delay DESC
LIMIT 50;
```

Expected plan:

```text
-> Limit: 50 row(s)
    -> Sort: flight.dep_delay DESC, limit input to 50 row(s) per chunk
        -> Filter: (flight.dep_delay > 0)
            -> Table scan on flight
```

**~1.3–1.7 s.** The `Sort` node is the filesort.

### E2 — Add the index

```sql
CREATE INDEX idx_dep_delay ON flight (dep_delay);
```

Re-run the query:

```sql
EXPLAIN ANALYZE
SELECT flight_id, dep_delay
FROM flight
WHERE dep_delay > 0
ORDER BY dep_delay DESC
LIMIT 50;
```

Expected plan:

```text
-> Limit: 50 row(s)
    -> Filter: (flight.dep_delay > 0)
        -> Covering index range scan on flight using idx_dep_delay
           over (0 < dep_delay) (reverse)
```

**~0.3–1 ms.** No `Sort` node; the index supplies the ordering.

Key points:
- **Index-provided ordering:** `(reverse)` means MySQL walks the index backwards.
- **Covering index:** `dep_delay` is the key and `flight_id` (the primary key) is stored
  in every secondary-index entry, so no table lookup is needed.
- **`LIMIT` stops early:** the estimate may say millions of rows match, but only 50 are
  actually read.

### E3 — Clean up

```sql
DROP INDEX idx_dep_delay ON flight;
```

---

## Optional — E4: selectivity (if time allows)

```sql
-- Baseline: no index on dep_delay
EXPLAIN ANALYZE SELECT COUNT(*) FROM flight WHERE dep_delay > 600;
-- ~1.2 s: full table scan

CREATE INDEX idx_dep_delay ON flight (dep_delay);

EXPLAIN ANALYZE SELECT COUNT(*) FROM flight WHERE dep_delay > 600;
-- ~1 ms: very selective, index range scan

EXPLAIN ANALYZE SELECT COUNT(*) FROM flight WHERE dep_delay > 1;
-- ~220 ms: low selectivity, index is much less useful

DROP INDEX idx_dep_delay ON flight;
```

Talking point: the same index is excellent for a selective predicate and poor for a
non-selective one — predicate selectivity drives the optimizer's choice.

---

## Safety and cleanup

### Only drop these three experiment indexes
```sql
DROP INDEX idx_origin_date ON flight;
DROP INDEX idx_date_origin ON flight;
DROP INDEX idx_dep_delay ON flight;
```

**Never** drop `idx_origin`, `idx_dest`, `idx_flight_date`, `idx_airline`,
`fk_flight_tail`, or `fk_flight_cancel` — several are required by foreign keys.

### Common issues

| Symptom | Meaning | Fix |
|---|---|---|
| `Duplicate key name` | Index already exists | Drop it first, or skip the create |
| `Can't DROP ... needed in a foreign key` | You targeted a production index | Stop — do not drop it |
| `CREATE INDEX` seems stuck | Building on 7M rows | Wait 10–30 s; do not Ctrl-C |
| Timings inconsistent | Cold cache / concurrent load | Run the query twice; use the second |

### Safe reset (drops experiment indexes only if present)

```sql
SET @db = 'flightscope', @tb = 'flight';

SET @ix = 'idx_origin_date';
SET @sql = (SELECT IF(COUNT(*) > 0, CONCAT('DROP INDEX ', @ix, ' ON ', @tb), 'DO 0')
            FROM information_schema.statistics
            WHERE table_schema = @db AND table_name = @tb AND index_name = @ix);
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @ix = 'idx_date_origin';
SET @sql = (SELECT IF(COUNT(*) > 0, CONCAT('DROP INDEX ', @ix, ' ON ', @tb), 'DO 0')
            FROM information_schema.statistics
            WHERE table_schema = @db AND table_name = @tb AND index_name = @ix);
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @ix = 'idx_dep_delay';
SET @sql = (SELECT IF(COUNT(*) > 0, CONCAT('DROP INDEX ', @ix, ' ON ', @tb), 'DO 0')
            FROM information_schema.statistics
            WHERE table_schema = @db AND table_name = @tb AND index_name = @ix);
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;
```

### Final state check

```sql
SELECT index_name
FROM information_schema.statistics
WHERE table_schema = 'flightscope' AND table_name = 'flight'
GROUP BY index_name
ORDER BY index_name;
```

Back to the 7 baseline indexes = clean.

---

## One-screen cheat sheet

```sql
-- D: E1b column order
EXPLAIN ANALYZE SELECT COUNT(*), ROUND(AVG(dep_delay),2) FROM flight
  WHERE origin='ORD' AND flight_date BETWEEN '2025-02-01' AND '2025-02-28';  -- baseline
CREATE INDEX idx_origin_date ON flight (origin, flight_date);
EXPLAIN ANALYZE SELECT COUNT(*), ROUND(AVG(dep_delay),2) FROM flight
  WHERE origin='ORD' AND flight_date BETWEEN '2025-02-01' AND '2025-02-28';  -- fast
DROP INDEX idx_origin_date ON flight;
CREATE INDEX idx_date_origin ON flight (flight_date, origin);
EXPLAIN ANALYZE SELECT COUNT(*), ROUND(AVG(dep_delay),2) FROM flight
  WHERE origin='ORD' AND flight_date BETWEEN '2025-02-01' AND '2025-02-28';  -- slow again
DROP INDEX idx_date_origin ON flight;

-- E: E2 sorting
EXPLAIN ANALYZE SELECT flight_id, dep_delay FROM flight
  WHERE dep_delay > 0 ORDER BY dep_delay DESC LIMIT 50;                       -- filesort
CREATE INDEX idx_dep_delay ON flight (dep_delay);
EXPLAIN ANALYZE SELECT flight_id, dep_delay FROM flight
  WHERE dep_delay > 0 ORDER BY dep_delay DESC LIMIT 50;                       -- index order
DROP INDEX idx_dep_delay ON flight;
```
