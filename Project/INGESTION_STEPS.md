# FlightScope — Ingestion Steps (`ingest.py`)

A concise reference for what the ingestion script does, function by function, and how
`main()` moves data from BTS archives to the final MySQL tables.

For the deeper CSV-formatting rationale, see `INGESTION_PIPELINE.md`.

---

## What the script does

1. Downloads one BTS *Reporting Carrier On-Time Performance* ZIP per month.
2. Extracts the monthly CSV.
3. Scans the CSVs once to discover dimensions (airlines, airports, aircraft, dates,
   cancellation codes, delay-cause types).
4. Bulk-loads those dimensions into MySQL.
5. Scans the CSVs again to build the `FLIGHT` fact rows and normalized
   `FLIGHT_DELAY_CAUSE` rows.
6. Bulk-loads the facts and prints a summary.

It is **idempotent**: `schema.sql` drops and recreates all tables on every run.
Downloaded ZIPs are cached in `data/`.

---

## Configuration (top of the file)

| Constant | Purpose |
|---|---|
| `DB_NAME` / `DB_HOST` / `DB_PORT` / `DB_USER` / `DB_PASS` | MySQL connection (overridable via environment variables). |
| `BTS_URL` | Monthly BTS ZIP URL template (`..._{year}_{month}.zip`). |
| `OPENFLIGHTS_URL` | Source of airport names and coordinates. |
| `AIRLINE_NAMES` | Maps carrier codes (e.g. `AA`) to names. |
| `DELAY_CAUSES` | The five BTS delay columns → cause codes. |
| `CAUSE_DESC` / `DEFAULT_CANCEL_DESC` | Lookup descriptions for delay causes and cancellation codes. |

---

## Helper functions

| Function | What it does |
|---|---|
| `log(msg)` | Prints a `[ingest] ...` progress line, flushed immediately. |
| `int_or_none(value)` | Converts BTS numeric strings (`"-3.00"`, `"2475.00"`) to integers; blank / `"NULL"` → `None`. |
| `float_or_none(value)` | Same for floating-point values (used for latitude/longitude). |
| `sql_val(value)` | Prepares a value for `LOAD DATA`: `None` → `\N` (SQL NULL), sanitizes strings, empty → `\N`. |
| `nth_weekday(year, month, weekday, n)` | Date of the *n*-th weekday in a month (e.g. 3rd Monday of January). |
| `last_weekday(year, month, weekday)` | Last given weekday of a month (e.g. last Monday of May). |
| `is_holiday(date)` | Returns 1 for U.S. holidays (fixed + movable), else 0. |

## Download / extraction

| Function | What it does |
|---|---|
| `ensure_zip(year, month)` | Returns a cached ZIP if present; otherwise downloads it to `data/otp_YYYY_MM.zip` via a `.part` file and atomic rename. |
| `extract_csv(zip_path, year, month)` | Extracts the ZIP's CSV into `data/YYYY_MM/` and returns its path. |
| `load_openflights()` | Downloads/caches OpenFlights `airports.dat`; returns `{IATA: (name, city, lat, lon)}`. |

## CSV + MySQL helpers

| Function | What it does |
|---|---|
| `write_csv(path, header, rows)` | Writes a header and rows with `\n` line endings, applying `sql_val` to every value. |
| `split_sql(text)` | Removes `--` comments and splits `schema.sql` into individual statements. |
| `load_local(conn, table, columns, path)` | Runs `LOAD DATA LOCAL INFILE` (comma-separated, optional `"` quoting, `\n` lines, skip header). |
| `connect(database=None)` | Opens a PyMySQL connection with `local_infile=True`, `utf8mb4`, `autocommit=False`. |

---

## `main()` — step by step

1. **Parse arguments** — `--year` (default 2025) and `--months` (default `1 2 3`).
2. **Download + extract each month** — `ensure_zip()` → `extract_csv()`; collect CSV paths.
3. **Load airport enrichment** — `load_openflights()` builds the IATA → (name, lat, lon) map.
4. **Bootstrap MySQL** — connect as root; `CREATE DATABASE IF NOT EXISTS flightscope`;
   `SET GLOBAL local_infile = 1`.
5. **Create the schema** — connect to `flightscope` and execute every statement from
   `schema.sql` (drops and recreates the 8 tables).
6. **Pass 1 — discover dimensions** — scan all rows and collect distinct:
   - airline code → name (`AIRLINE_NAMES`, fallback to the code),
   - airport code → (name, city, state, lat, lon) from BTS + OpenFlights,
   - tail numbers,
   - dates → derived `year / month / day / day_of_week / is_holiday`,
   - cancellation codes (default A–D plus any seen).
7. **Write six dimension CSVs** — `airlines.csv`, `airports.csv`, `aircraft.csv`,
   `dates.csv`, `cancellation_codes.csv`, `delay_cause_types.csv`.
8. **Bulk-load dimensions** — FK-safe order:
   `airline → airport → aircraft → date_dim → cancellation_code → delay_cause_type`.
   Commit.
9. **Pass 2 — build facts** — stream the CSVs again; for each row:
   - assign a sequential `flight_id`,
   - write the 20 `FLIGHT` columns,
   - if **not cancelled/diverted**, emit one `FLIGHT_DELAY_CAUSE` row per cause with
     `minutes > 0` (the five wide BTS columns become rows),
   - log progress every 250,000 flights.
10. **Bulk-load facts** — `flight` first, then `flight_delay_cause` (FK order). Commit.
11. **Print summary** — exact counts for flights, delay causes, airports, and the
    min/max flight date.

---

## Data flow

```text
BTS ZIP ──► CSV
              │
              ├─ PASS 1 ─► 6 dimension CSVs ─► LOAD DATA ─► 6 dimension tables
              │
              └─ PASS 2 ─► flights.csv ──────► LOAD DATA ─► FLIGHT
                        └─ delay_causes.csv ─► LOAD DATA ─► FLIGHT_DELAY_CAUSE
```

## Why two passes

- **Referential integrity:** every `FLIGHT` row references dimensions, so those rows must
  exist before the facts load.
- **Memory safety:** millions of fact rows are streamed to disk and bulk-loaded; the full
  dataset is never held in Python memory.

---

## Run commands

```bash
# full year 2025
.venv/bin/python ingest.py --year 2025 --months 1 2 3 4 5 6 7 8 9 10 11 12

# single month (fast validation)
.venv/bin/python ingest.py --year 2025 --months 1
```
