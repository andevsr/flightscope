# Database Demo Commands

Copy-paste commands for the Phase II demo (rubric section **B — Database**:
implemented schema, representative data, important relationships, approximate size).

Tip: `-t` prints tables; in the interactive client use `\G` instead of `;` for
vertical output, and `\s` for connection status.

---

## 0. Connect

```bash
mysql -u root flightscope
```

One-off (no interactive session):

```bash
mysql -u root flightscope -t -e "SELECT ...;"
```

---

## 1. Database at a glance (one query)

Shows every table, approximate rows, column count, and size — a great opening screen.

```sql
SELECT t.table_name, t.table_rows AS approx_rows, c.n_cols,
       ROUND((t.data_length + t.index_length) / 1024 / 1024, 1) AS size_mb
FROM information_schema.tables t
JOIN (SELECT table_name, COUNT(*) AS n_cols
      FROM information_schema.columns
      WHERE table_schema = 'flightscope'
      GROUP BY table_name) c
  ON c.table_name = t.table_name
WHERE t.table_schema = 'flightscope'
ORDER BY (t.data_length + t.index_length) DESC;
```

Expected:

```text
flight             1,638,213   20   337.2 MB
flight_delay_cause   502,701    3    35.1 MB
aircraft               5,787    1     0.2 MB
airport                  333    6     0.1 MB
airline                   14    2     0.0 MB
cancellation_code          4    2     0.0 MB
date_dim                  90    6     0.0 MB
delay_cause_type           5    2     0.0 MB
```

---

## 2. Schema

```sql
-- List the 8 tables
SHOW TABLES;

-- Full DDL for the fact table (shows columns, keys, and foreign keys)
SHOW CREATE TABLE flight\G

-- Full DDL for the normalized delay-cause table
SHOW CREATE TABLE flight_delay_cause\G

-- Column-by-column view
DESCRIBE flight;
DESCRIBE flight_delay_cause;
```

All tables at once (shell loop):

```bash
for t in airline airport aircraft date_dim cancellation_code delay_cause_type flight flight_delay_cause; do
  echo "===== $t ====="
  mysql -u root flightscope -e "SHOW CREATE TABLE $t\G"
done
```

---

## 3. Relationships (foreign keys)

```sql
SELECT kcu.table_name          AS child_table,
       kcu.column_name         AS child_col,
       kcu.referenced_table_name AS parent_table,
       kcu.referenced_column_name AS parent_col
FROM information_schema.key_column_usage kcu
WHERE kcu.table_schema = 'flightscope'
  AND kcu.referenced_table_name IS NOT NULL
ORDER BY kcu.table_name, kcu.column_name;
```

Expected — 8 foreign keys:

```text
flight.cancellation_code -> cancellation_code.code
flight.dest              -> airport.airport_code
flight.flight_date       -> date_dim.flight_date
flight.origin            -> airport.airport_code   (airport used twice)
flight.reporting_airline -> airline.carrier_code
flight.tail_number       -> aircraft.tail_number
flight_delay_cause.cause_code -> delay_cause_type.cause_code
flight_delay_cause.flight_id  -> flight.flight_id
```

**Relationship in action** — join a flight across four tables:

```sql
SELECT f.flight_id, f.flight_date, a.name AS airline,
       f.origin, o.city AS origin_city,
       f.dest,   d.city AS dest_city,
       f.dep_delay
FROM flight f
JOIN airline a ON a.carrier_code = f.reporting_airline
JOIN airport o ON o.airport_code = f.origin
JOIN airport d ON d.airport_code = f.dest
WHERE f.flight_id = 1;
```

Expected:

```text
1 | 2025-01-01 | American Airlines | JFK | New York, NY | LAX | Los Angeles, CA | -3
```

---

## 4. Indexes

```sql
SELECT index_name,
       GROUP_CONCAT(column_name ORDER BY seq_in_index) AS cols,
       IF(non_unique = 0, 'UNIQUE', '') AS kind
FROM information_schema.statistics
WHERE table_schema = 'flightscope'
  AND table_name = 'flight'
GROUP BY index_name, non_unique
ORDER BY index_name;
```

Or simply:

```sql
SHOW INDEX FROM flight;
```

Current baseline indexes on `flight`:

```text
PRIMARY          flight_id            (unique)
idx_flight_date  flight_date
idx_airline      reporting_airline
idx_origin       origin
idx_dest         dest
fk_flight_tail   tail_number
fk_flight_cancel cancellation_code
```

---

## 5. Database size

```sql
-- Total size
SELECT ROUND(SUM(data_length + index_length) / 1024 / 1024, 1) AS total_mb,
       ROUND(SUM(data_length) / 1024 / 1024, 1)                  AS data_mb,
       ROUND(SUM(index_length) / 1024 / 1024, 1)                 AS index_mb
FROM information_schema.tables
WHERE table_schema = 'flightscope';
```

Expected: **372.6 MB total** = 141.5 MB data + 231.1 MB indexes.

Per table:

```sql
SELECT table_name,
       ROUND(data_length / 1024 / 1024, 1)  AS data_mb,
       ROUND(index_length / 1024 / 1024, 1) AS index_mb,
       ROUND((data_length + index_length) / 1024 / 1024, 1) AS total_mb
FROM information_schema.tables
WHERE table_schema = 'flightscope'
ORDER BY (data_length + index_length) DESC;
```

**Talking point:** the index footprint is larger than the data because the
1.65M-row fact table carries six secondary indexes (the FK indexes plus the
single-column ones used by the workload).

---

## 6. Row counts

`table_rows` above is an estimate. Exact counts:

```sql
SELECT 'airline' AS table_name, COUNT(*) AS n FROM airline
UNION ALL SELECT 'airport',            COUNT(*) FROM airport
UNION ALL SELECT 'aircraft',           COUNT(*) FROM aircraft
UNION ALL SELECT 'date_dim',           COUNT(*) FROM date_dim
UNION ALL SELECT 'cancellation_code',  COUNT(*) FROM cancellation_code
UNION ALL SELECT 'delay_cause_type',   COUNT(*) FROM delay_cause_type
UNION ALL SELECT 'flight',             COUNT(*) FROM flight
UNION ALL SELECT 'flight_delay_cause', COUNT(*) FROM flight_delay_cause;
```

Expected: **1,645,503 flights**, **501,698 delay causes**, 333 airports, 14 airlines.

---

## 7. Representative data

```sql
SELECT * FROM airline ORDER BY carrier_code;

SELECT * FROM airport
WHERE airport_code IN ('JFK', 'LAX', 'ORD');

SELECT * FROM date_dim ORDER BY flight_date LIMIT 3;

SELECT * FROM delay_cause_type;

SELECT flight_id, flight_date, reporting_airline, origin, dest,
       dep_delay, arr_delay, cancelled
FROM flight ORDER BY flight_id LIMIT 5;

SELECT flight_id, cause_code, delay_minutes
FROM flight_delay_cause ORDER BY flight_id, cause_code LIMIT 5;
```

Sample `airport` rows:

```text
JFK  John F Kennedy International Airport   New York, NY     NY   40.639801  -73.778900
LAX  Los Angeles International Airport      Los Angeles, CA  CA   33.942501  -118.407997
ORD  Chicago O'Hare International Airport   Chicago, IL      IL   41.978600  -87.904800
```

Sample `flight` rows:

```text
1 | 2025-01-01 | AA | JFK | LAX | -3 | -7 | 0
2 | 2025-01-02 | AA | JFK | LAX | -7 |  2 | 0
```

Sample `flight_delay_cause` rows (note: several rows per delayed flight):

```text
12 | CARRIER       | 204
12 | NAS           |  41
26 | NAS           |  25
62 | LATE_AIRCRAFT | 316
```

---

## 8. Storage engine and charset

```sql
SELECT DISTINCT engine, table_collation
FROM information_schema.tables
WHERE table_schema = 'flightscope';
```

Expected: `InnoDB`, `utf8mb4_0900_ai_ci`.

```sql
SHOW TABLE STATUS FROM flightscope LIKE 'flight'\G
```

---

## 9. Demo narration (30 seconds)

1. "The database has **8 tables** in a star-style model: one `FLIGHT` fact table,
   six dimensions, and a normalized `FLIGHT_DELAY_CAUSE` table."
2. "It holds **1,645,503 flights** for Q1 2025 and **372.6 MB** of data + indexes."
3. "There are **8 foreign keys**; `AIRPORT` is referenced twice (origin and
   destination), and `FLIGHT_DELAY_CAUSE` is one-to-many from `FLIGHT`."
4. "All tables are InnoDB with `utf8mb4`; the fact table carries six secondary
   indexes, which is why the index footprint (231 MB) exceeds the data (141 MB)."

---

## 10. One-block copy-paste for the live demo

```bash
mysql -u root flightscope -t -e "
SELECT t.table_name, t.table_rows AS approx_rows, c.n_cols,
       ROUND((t.data_length+t.index_length)/1024/1024,1) AS size_mb
FROM information_schema.tables t
JOIN (SELECT table_name, COUNT(*) n_cols FROM information_schema.columns
      WHERE table_schema='flightscope' GROUP BY table_name) c
  ON c.table_name=t.table_name
WHERE t.table_schema='flightscope' ORDER BY (t.data_length+t.index_length) DESC;
"
```
