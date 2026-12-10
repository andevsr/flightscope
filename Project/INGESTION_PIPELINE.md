# FlightScope — Ingestion Pipeline: CSV → SQL Tables

This document explains **every formatting step** that turns a raw BTS CSV row into
rows in the final MySQL tables, and **why** each step exists. It complements
`ingest.py`; function names below refer to that file.

---

## Big picture

```
BTS monthly ZIP
      │  ensure_zip() / extract_csv()
      ▼
raw CSV  (one row per flight, ~110 string columns)
      │
      ├── PASS 1  (dimension discovery)
      │       scan all rows, collect DISTINCT keys
      │       → airlines.csv, airports.csv, aircraft.csv,
      │         dates.csv, cancellation_codes.csv, delay_cause_types.csv
      │       → LOAD DATA LOCAL INFILE into dimension tables
      │
      └── PASS 2  (fact building)
              stream rows, assign flight_id, normalize delay causes
              → flights.csv, delay_causes.csv
              → LOAD DATA LOCAL INFILE into FLIGHT, FLIGHT_DELAY_CAUSE
```

Two passes are used for two reasons:

1. **Foreign-key integrity.** Every `FLIGHT` row points at an airline, two
   airports, an aircraft, a date, and (sometimes) a cancellation code. Those
   dimension rows must exist *before* the fact rows load.
2. **Memory safety.** 1.6M fact rows are never held in Python memory; they are
   streamed straight to disk and bulk-loaded.

---

## The raw input has quirks

BTS CSVs are not "clean" numbers. From a real row in the January 2025 file:

```text
FlightDate        = '2025-01-01'
Reporting_Airline = 'AA'
Tail_Number       = 'N104NN'
Origin            = 'JFK'
OriginCityName    = 'New York, NY'
Dest              = 'LAX'
CRSDepTime        = '0659'
DepDelay          = '-3.00'      <-- number stored as a decimal string
Distance          = '2475.00'    <-- same
Cancelled         = '0.00'
CancellationCode  = ''           <-- blank, not NULL
CarrierDelay      = ''           <-- delay causes blank on on-time flights
```

The formatting rules below exist to turn these quirks into correct SQL values.

---

## The five formatting rules

### 1. `int_or_none()` — clean numbers, preserve missing values

```python
def int_or_none(value):
    if value is None:
        return None
    value = str(value).strip()
    if value == "" or value.upper() == "NULL":
        return None
    try:
        return int(float(value))
    except ValueError:
        return None
```

- BTS writes numbers as strings, often with decimals: `'-3.00'`, `'2475.00'`.
  `float()` then `int()` yields `-3` and `2475`.
- A blank or `'NULL'` becomes Python `None`, **not** `0`. This matters: a missing
  delay is not a zero-minute delay.

### 2. `sql_val()` — write a real NULL (`\N`), and keep the CSV safe

```python
def sql_val(value):
    if value is None:
        return "\\N"                      # MySQL NULL marker for LOAD DATA
    if isinstance(value, str):
        value = value.replace("\\", "/").replace('"', "'").strip()
        return value if value else "\\N"
    return value
```

This is the most important formatting rule.

- **Why `\N`?** `LOAD DATA` does **not** treat an empty field as NULL. An empty
  field loads as `0` for numeric columns and `''` for string columns. That would:
  - turn a missing `tail_number` into `''`, which violates the FK to `aircraft`;
  - turn a missing delay into `0` instead of NULL.
  Writing the two characters `\N` tells MySQL "this is NULL".
- **Why sanitize strings?** The escape character is the default backslash, so a
  literal `\` would be misread. Double quotes would collide with the CSV quoting.
  Replacing `\` → `/` and `"` → `'` keeps the file unambiguous.

### 3. `lineterminator="\n"` — match `LINES TERMINATED BY '\n'`

Python's `csv.writer` defaults to `\r\n`. Our `LOAD DATA` statement terminates
lines with `'\n'`, so a stray `\r` would be appended to the **last column of every
row**. Writing `\n` explicitly prevents that.

### 4. Quote-and-skip: `OPTIONALLY ENCLOSED BY '"'` + `IGNORE 1 LINES`

- City names contain commas: `New York, NY`. `csv.writer` wraps such fields in
  double quotes; the `LOAD DATA` clause must be told to unwrap them.
- Every generated CSV has a header row; `IGNORE 1 LINES` skips it.

### 5. Surrogate `flight_id` — a key BTS does not provide

BTS has no single unique identifier per flight row. In pass 2 we assign a
sequential integer (`1, 2, 3, …`). This gives:

- a stable primary key for `FLIGHT`;
- a value that `FLIGHT_DELAY_CAUSE` can reference immediately, without a second
  database lookup to discover the generated ID.

---

## Pass 1 — dimension discovery

One scan of every CSV row builds five dictionaries/sets. Using sets/dicts
de-duplicates automatically, so each dimension row is written once.

| Table | Source column(s) | Transformation |
|---|---|---|
| `airline` | `Reporting_Airline` | code + name from `AIRLINE_NAMES` (fallback: the code itself) |
| `airport` | `Origin` / `Dest`, `OriginCityName` / `DestCityName`, `OriginState` / `DestState` | code; city/state from BTS; name + lat/lon from OpenFlights (matched on IATA code); fallback `"<CODE> Airport"` |
| `aircraft` | `Tail_Number` (non-blank) | distinct tail numbers |
| `date_dim` | `FlightDate` | expand into `year, month, day_of_month, day_of_week, is_holiday` |
| `cancellation_code` | `CancellationCode` | default `A–D` mapping plus any code actually seen |
| `delay_cause_type` | (constant) | the five cause codes |

### `airport` — enriching BTS with OpenFlights

BTS gives airport codes, city, and state, but **not coordinates**. We match the
IATA code against OpenFlights `airports.dat` to fill `name`, `latitude`,
`longitude`. Real loaded rows:

```text
JFK  John F Kennedy International Airport   New York, NY     NY   40.639801  -73.778900
LAX  Los Angeles International Airport      Los Angeles, CA  CA   33.942501  -118.407997
```

### `date_dim` — derived calendar attributes

```python
d = dt.date.fromisoformat(fd)
(d, d.year, d.month, d.day, d.isoweekday() % 7, is_holiday(d))
```

- `day_of_week` uses `isoweekday() % 7` so that **0 = Sunday … 6 = Saturday**.
- `is_holiday` covers fixed dates (New Year, Jul 4, Nov 11, Dec 25) plus
  nth-weekday holidays (MLK, Presidents, Memorial, Labor, Columbus, Thanksgiving).
- Purpose: grouping/ordering by calendar attributes without recomputing them, and
  consistent labels across queries.

### `cancellation_code` and `delay_cause_type` — small lookups

```text
A = Carrier      CARRIER
B = Weather      WEATHER
C = National Air System   NAS
D = Security     SECURITY
                  LATE_AIRCRAFT
```

Purpose: store a short code in the fact tables and keep human-readable text in a
lookup, so the workload can join and group by cause/reason.

---

## Dimension CSVs → SQL tables

Each dimension is written with a header and loaded in FK-safe order.

### `airlines.csv`
```text
carrier_code,name
AA,American Airlines
...
```
`carrier_code` is the BTS code; `name` is human-readable (used by the UI and Q1).

### `airports.csv`
```text
airport_code,name,city,state,latitude,longitude
JFK,John F Kennedy International Airport,"New York, NY",NY,40.639801,-73.778900
```
Note the quoted `"New York, NY"` — this is why load uses
`OPTIONALLY ENCLOSED BY '"'`.

### `aircraft.csv`
```text
tail_number
N104NN
...
```
Only non-blank tails are included. Flights without a tail store `\N` (NULL) and
the FK permits NULL.

### `dates.csv`
```text
flight_date,year,month,day_of_month,day_of_week,is_holiday
2025-01-01,2025,1,1,3,1
```
(2025-01-01 is a Wednesday → `3`, and New Year's Day → `1`.)

### `cancellation_codes.csv`
```text
code,description
A,Carrier
B,Weather
...
```

### `delay_cause_types.csv`
```text
cause_code,description
CARRIER,Carrier
WEATHER,Weather
...
```

Then each file is bulk-loaded with:

```sql
LOAD DATA LOCAL INFILE '<path>'
INTO TABLE <table>
FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"'
LINES TERMINATED BY '\n'
IGNORE 1 LINES (<columns>);
```

---

## Pass 2 — turning one raw row into fact rows

Pass 2 streams the CSVs again and writes two files at once:
`flights.csv` and `delay_causes.csv`.

### Column mapping (`FLIGHT`)

| BTS column | `flight` column | Transformation |
|---|---|---|
| *(assigned)* | `flight_id` | sequential integer |
| `FlightDate` | `flight_date` | trimmed string |
| `Reporting_Airline` | `reporting_airline` | trimmed string (FK) |
| `Tail_Number` | `tail_number` | blank → `None` → `\N` |
| `Origin` | `origin` | trimmed string (FK) |
| `Dest` | `dest` | trimmed string (FK) |
| `Flight_Number_Reporting_Airline` | `flight_number` | `int_or_none` |
| `CRSDepTime` | `crs_dep_time` | `int_or_none` |
| `DepTime` | `dep_time` | `int_or_none` |
| `DepDelay` | `dep_delay` | `int_or_none` (may be negative) |
| `DepDelayMinutes` | `dep_delay_minutes` | `int_or_none` |
| `ArrTime` | `arr_time` | `int_or_none` |
| `ArrDelay` | `arr_delay` | `int_or_none` |
| `Cancelled` | `cancelled` | `int_or_none(...) or 0` |
| `CancellationCode` | `cancellation_code` | blank → `None` → `\N` |
| `Diverted` | `diverted` | `int_or_none(...) or 0` |
| `AirTime` | `air_time` | `int_or_none` |
| `TaxiOut` | `taxi_out` | `int_or_none` |
| `TaxiIn` | `taxi_in` | `int_or_none` |
| `Distance` | `distance` | `int_or_none` |

### Worked example (the real row above)

```text
flights.csv row:
1,2025-01-01,AA,N104NN,JFK,LAX,1,659,656,-3,0,1013,-7,0,\N,0,345,23,9,2475
```

Why each interesting value:

- `-3.00` → `-3` (early departure; negative is preserved).
- `CancellationCode = ''` → `\N` (NULL), not `''`.
- `Cancelled`/`Diverted` `'0.00'` → `0`.
- All delay-cause columns are blank, so this flight contributes **no** rows to
  `flight_delay_cause`.

### Delay-cause normalization

The BTS file stores delay minutes in **five wide columns**:

```text
CarrierDelay, WeatherDelay, NASDelay, SecurityDelay, LateAircraftDelay
```

We turn them into **rows**:

```python
for col, cause_code in DELAY_CAUSES:          # e.g. ("CarrierDelay", "CARRIER")
    minutes = int_or_none(row.get(col))
    if not cancelled and not diverted and minutes and minutes > 0:
        cw.writerow([flight_id, cause_code, minutes])
```

Example: a delayed flight 99 wrote three rows:

```text
flight_id,cause_code,delay_minutes
99,CARRIER,14
99,LATE_AIRCRAFT,33
99,NAS,7
```

**Why normalize?**

- Avoids five sparse columns that are blank for ~80% of flights.
- Makes `GROUP BY cause` natural and efficient (Q3, delay analysis).
- Creates a genuine one-to-many join for the query workload.
- Only positive, non-cancelled/non-diverted causes are stored, so the table
  contains only real delay attributions.

---

## Load order and foreign-key safety

The order below guarantees referenced rows exist before they are referenced:

```text
1. airline
2. airport
3. aircraft
4. date_dim
5. cancellation_code
6. delay_cause_type
7. flight
8. flight_delay_cause
```

Nullability is deliberate:

| Column | Nullable? | Why |
|---|---|---|
| `flight.tail_number` | yes | some (often cancelled) flights have no tail |
| `flight.cancellation_code` | yes | only cancelled flights have a reason |
| delay/time columns | yes | missing for cancelled/diverted flights |
| `flight.cancelled`, `flight.diverted` | no (default 0) | always a 0/1 indicator |

---

## Why `LOAD DATA` instead of row-by-row `INSERT`

- 1.65M fact rows + 0.5M delay rows is a lot for Python `executemany`.
- `LOAD DATA LOCAL INFILE` sends a file to MySQL and lets the server parse it,
  which is far faster.
- The client must allow it (`local_infile=True`); the server must have
  `local_infile=ON`, which `ingest.py` sets with
  `SET GLOBAL local_infile = 1`.

---

## End-to-end summary

| Stage | Input | Output | Purpose |
|---|---|---|---|
| Download | BTS URL | `data/otp_YYYY_MM.zip` | reproducible acquisition |
| Extract | ZIP | one CSV/month | raw source |
| Pass 1 | all CSVs | 6 dimension CSV files | discover + de-duplicate keys |
| Load dimensions | dimension CSVs | 6 dimension tables | satisfy future FKs |
| Pass 2 | all CSVs | `flights.csv`, `delay_causes.csv` | build facts + normalize causes |
| Load facts | fact CSVs | `FLIGHT`, `FLIGHT_DELAY_CAUSE` | final queryable tables |
| Validate | tables | counts + date range | confirm completeness |

The result is a normalized, FK-consistent database that the workload and
physical-design experiments run against.
