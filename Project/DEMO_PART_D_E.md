# Demo — Parts D & E Step-by-Step

Covers the **physical-design experiment (D)** and **query processing (E)** sections of the
Phase II demo. Every command here has been checked against the live database.

> Timing note: absolute numbers vary with the OS/page cache (you'll see ~400–700 ms for the
> E1b baseline and ~1.3–1.7 s for the E2 baseline). What matters is the **plan shape** and the
> **order-of-magnitude change**, not the exact millisecond value.

---

## Pre-flight (30 seconds)

Open a MySQL session:

```bash
mysql -u root flightscope
```

Check that no experiment indexes are left over:

```sql
SELECT index_name,
       GROUP_CONCAT(column_name ORDER BY seq_in_index) AS cols
FROM information_schema.statistics
WHERE table_schema = 'flightscope' AND table_name = 'flight'
GROUP BY index_name
ORDER BY index_name;
```

**Expected — exactly these 7, nothing else:**

```text
PRIMARY            flight_id
idx_flight_date    flight_date
idx_airline        reporting_airline
idx_origin         origin
idx_dest           dest
fk_flight_tail     tail_number
fk_flight_cancel   cancellation_code
```

If you see `idx_origin_date`, `idx_date_origin`, or `idx_dep_delay`, remove them before starting
(see “Safe reset” at the end). Do **not** drop any of the 7 above — several are required by
foreign keys.

Quick health check:

```sql
SELECT COUNT(*) FROM flight;         -- 7,001,619
```

---

# Part D — Physical-design experiment (≈5 min)

**Goal:** show a query plan and measured time **before** and **after** an index change, and explain
why it changed. We use **E1b: equality + range**, because it also demonstrates **column order**.

### D1. Baseline (no composite index)

```sql
EXPLAIN ANALYZE
SELECT COUNT(*) AS n, ROUND(AVG(dep_delay), 2) AS avg_dep_delay
FROM flight
WHERE origin = 'ORD'
  AND flight_date BETWEEN '2025-02-01' AND '2025-02-28';
```

**Say:** “This asks for ORD flights in February. The plan uses `idx_origin` — it finds all ORD
rows for the whole year (~327k) and then filters by date.”

**Look for:**

```text
-> Index lookup on flight using idx_origin (origin = 'ORD')
```

Note the `actual time=...` at the top of the tree.

### D2. Add the right composite index

```sql
CREATE INDEX idx_origin_date ON flight (origin, flight_date);
```

Wait for it to finish (a few seconds on 7M rows — **do not press Ctrl-C**). Then re-run the exact
same query:

```sql
EXPLAIN ANALYZE
SELECT COUNT(*) AS n, ROUND(AVG(dep_delay), 2) AS avg_dep_delay
FROM flight
WHERE origin = 'ORD'
  AND flight_date BETWEEN '2025-02-01' AND '2025-02-28';
```

**Look for:**

```text
-> Index lookup on flight using idx_origin_date
   (origin = 'ORD', flight_date between '2025-02-01' and '2025-02-28')
```

**Say:** “Now MySQL seeks straight to ORD and only the February slice — it reads ~20k rows instead
of ~327k. This is why the composite index is faster.”

### D3. Change the column order

```sql
DROP INDEX idx_origin_date ON flight;
CREATE INDEX idx_date_origin ON flight (flight_date, origin);
```

Re-run the same query a third time:

```sql
EXPLAIN ANALYZE
SELECT COUNT(*) AS n, ROUND(AVG(dep_delay), 2) AS avg_dep_delay
FROM flight
WHERE origin = 'ORD'
  AND flight_date BETWEEN '2025-02-01' AND '2025-02-28';
```

**Say:** “The index has the same columns but the wrong order. The leading column is the **range**
column, so MySQL cannot use `origin` as an equality seek. The plan is back to roughly the baseline
speed.”

**Expected:** ~400–650 ms, either a range scan on `idx_date_origin` with a filter or a fall back to
`idx_origin`.

### D4. Clean up (important)

```sql
DROP INDEX idx_date_origin ON flight;
```

Verify the index list is back to the 7 baseline indexes (repeat the pre-flight query).

**Talking point to close D:** “Same columns, different order — the equality column must come first,
the range column second. Indexes are not free: each one costs disk (≈30 MB here) and slows writes.”

---

# Part E — Query processing (≈5 min)

Pick **one** main example (E2 is the clearest) and optionally a second.

## E2 — Sorting: filesort vs index-provided ordering

### E1. Baseline

```sql
EXPLAIN ANALYZE
SELECT flight_id, dep_delay
FROM flight
WHERE dep_delay > 0
ORDER BY dep_delay DESC
LIMIT 50;
```

**Look for:**

```text
-> Sort: flight.dep_delay DESC, limit input to 50 row(s) per chunk
    -> Filter: (flight.dep_delay > 0)
        -> Table scan on flight
```

**Say:** “There is no index on `dep_delay`, so MySQL scans all 7M rows and performs a **filesort**
to find the top 50. That is the internal-sorting cost.” (~1.3–1.7 s)

### E2. Add the index

```sql
CREATE INDEX idx_dep_delay ON flight (dep_delay);
```

Re-run the same query:

```sql
EXPLAIN ANALYZE
SELECT flight_id, dep_delay
FROM flight
WHERE dep_delay > 0
ORDER BY dep_delay DESC
LIMIT 50;
```

**Look for:**

```text
-> Covering index range scan on flight using idx_dep_delay
   over (0 < dep_delay) (reverse)
```

**Say:** “Now MySQL walks the index backwards and stops after 50 rows — no sort at all. It's a
**covering** index because `flight_id` (the primary key) is stored in every secondary-index entry,
so it never has to touch the table. That's why it drops to about a millisecond.” (~1 ms)

### E3. Clean up

```sql
DROP INDEX idx_dep_delay ON flight;
```

---

## Optional second example — E4: selectivity

Only if time allows. Do it **after** dropping `idx_dep_delay`.

```sql
-- Baseline: no index on dep_delay
EXPLAIN ANALYZE SELECT COUNT(*) FROM flight WHERE dep_delay > 600;
-- ~1.2 s: full table scan

CREATE INDEX idx_dep_delay ON flight (dep_delay);

EXPLAIN ANALYZE SELECT COUNT(*) FROM flight WHERE dep_delay > 600;
-- ~1 ms: index range scan, very few rows qualify

EXPLAIN ANALYZE SELECT COUNT(*) FROM flight WHERE dep_delay > 1;
-- ~220 ms: many rows qualify, so the index is much less useful

DROP INDEX idx_dep_delay ON flight;
```

**Say:** “The same index is excellent for a selective predicate (>600 min) and poor for a
non-selective one (>1 min, ~2.6M rows). That is predicate selectivity — the optimizer weighs how
many rows an index actually eliminates.”

---

## Optional — E3: join

```sql
EXPLAIN ANALYZE
SELECT ap.city, COUNT(*) AS flights
FROM flight f
JOIN airport ap ON ap.airport_code = f.origin
WHERE f.flight_date BETWEEN '2025-03-01' AND '2025-03-31'
GROUP BY ap.city
ORDER BY flights DESC
LIMIT 10;
```

**Say:** “The plan is a **nested-loop join** driven by the small `airport` table, with an
`idx_origin` lookup for each airport. Relation sizes matter: the dimension is tiny (352 rows), the
fact table is 7M, so driving from `airport` and probing the index is reasonable. MySQL could also
use a hash join; the optimizer chose nested loop here.”

(No index to clean up.)

---

# Safety: how to make sure nothing breaks

### Do NOT drop these
`idx_origin`, `idx_dest`, `idx_flight_date`, `idx_airline`, `fk_flight_tail`, `fk_flight_cancel` —
several are required by foreign keys and the workload. Only ever drop the three **experiment**
indexes: `idx_origin_date`, `idx_date_origin`, `idx_dep_delay`.

### Common errors and what to do

| Error | Meaning | Fix |
|---|---|---|
| `Duplicate key name 'idx_...'` | index already exists | drop it first, or skip the CREATE |
| `Can't DROP 'idx_origin'; check that it exists` / needed in a FK | you aimed at a production index | stop — do not drop it |
| Query seems slower than expected | cold cache / other load | run the same EXPLAIN ANALYZE twice; use the second |
| CREATE INDEX seems to hang | building on 7M rows | wait 10–30 s; do not Ctrl-C |

### If you accidentally leave an index
Nothing is broken — the database still works. Just drop it before the next baseline comparison.
Check with the pre-flight query.

### Safe reset (drops experiment indexes only if they exist)

Run this whole block; it is safe even if none exist:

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

### Fallback if live timings misbehave
`experiments_results.md` already contains every plan and timing from the full-year data. If MySQL
is slow or a query surprises you, open that file and narrate from it.

### Final check before you leave the demo
```sql
SELECT index_name FROM information_schema.statistics
WHERE table_schema='flightscope' AND table_name='flight'
GROUP BY index_name ORDER BY index_name;
```
Back to the 7 baseline indexes = clean state.

---

## One-screen cheat sheet

```sql
-- D: E1b column order
EXPLAIN ANALYZE SELECT COUNT(*), ROUND(AVG(dep_delay),2) FROM flight
  WHERE origin='ORD' AND flight_date BETWEEN '2025-02-01' AND '2025-02-28';   -- baseline (~600 ms)
CREATE INDEX idx_origin_date ON flight (origin, flight_date);
EXPLAIN ANALYZE SELECT COUNT(*), ROUND(AVG(dep_delay),2) FROM flight
  WHERE origin='ORD' AND flight_date BETWEEN '2025-02-01' AND '2025-02-28';   -- ~30 ms
DROP INDEX idx_origin_date ON flight;
CREATE INDEX idx_date_origin ON flight (flight_date, origin);
EXPLAIN ANALYZE SELECT COUNT(*), ROUND(AVG(dep_delay),2) FROM flight
  WHERE origin='ORD' AND flight_date BETWEEN '2025-02-01' AND '2025-02-28';   -- ~600 ms (wrong order)
DROP INDEX idx_date_origin ON flight;

-- E: E2 sorting
EXPLAIN ANALYZE SELECT flight_id, dep_delay FROM flight
  WHERE dep_delay > 0 ORDER BY dep_delay DESC LIMIT 50;                       -- filesort (~1.5 s)
CREATE INDEX idx_dep_delay ON flight (dep_delay);
EXPLAIN ANALYZE SELECT flight_id, dep_delay FROM flight
  WHERE dep_delay > 0 ORDER BY dep_delay DESC LIMIT 50;                       -- index order (~1 ms)
DROP INDEX idx_dep_delay ON flight;
```
