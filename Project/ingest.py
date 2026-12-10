#!/usr/bin/env python3

import argparse
import csv
import datetime as dt
import os
import sys
import urllib.request
import zipfile

import pymysql

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE, "data")
SCHEMA_PATH = os.path.join(BASE, "schema.sql")

DB_NAME = os.environ.get("DB_NAME", "flightscope")
DB_HOST = os.environ.get("DB_HOST", "127.0.0.1")
DB_PORT = int(os.environ.get("DB_PORT", "3306"))
DB_USER = os.environ.get("DB_USER", "root")
DB_PASS = os.environ.get("DB_PASS", "")

BTS_URL = (
    "https://transtats.bts.gov/PREZIP/"
    "On_Time_Reporting_Carrier_On_Time_Performance_1987_present_{year}_{month}.zip"
)
OPENFLIGHTS_URL = (
    "https://raw.githubusercontent.com/jpatokal/openflights/master/data/airports.dat"
)

AIRLINE_NAMES = {
    "9E": "Endeavor Air", "AA": "American Airlines", "AS": "Alaska Airlines",
    "B6": "JetBlue Airways", "C5": "CommutAir", "DL": "Delta Air Lines",
    "EV": "ExpressJet Airlines", "F9": "Frontier Airlines", "FL": "AirTran Airways",
    "G4": "Allegiant Air", "HA": "Hawaiian Airlines", "MQ": "Envoy Air",
    "NK": "Spirit Airlines", "OH": "PSA Airlines", "OO": "SkyWest Airlines",
    "PT": "Piedmont Airlines", "QX": "Horizon Air", "UA": "United Airlines",
    "US": "US Airways", "VX": "Virgin America", "WN": "Southwest Airlines",
    "YV": "Mesa Airlines", "YX": "Republic Airways",
}

# (BTS column, cause_code)
DELAY_CAUSES = [
    ("CarrierDelay", "CARRIER"),
    ("WeatherDelay", "WEATHER"),
    ("NASDelay", "NAS"),
    ("SecurityDelay", "SECURITY"),
    ("LateAircraftDelay", "LATE_AIRCRAFT"),
]
CAUSE_DESC = {
    "CARRIER": "Carrier", "WEATHER": "Weather", "NAS": "National Air System",
    "SECURITY": "Security", "LATE_AIRCRAFT": "Late Aircraft",
}
DEFAULT_CANCEL_DESC = {
    "A": "Carrier", "B": "Weather", "C": "National Air System", "D": "Security",
}


def log(msg):
    print(f"[ingest] {msg}", flush=True)


# --------------------------------------------------------------------------- #
# Parsing helpers
# --------------------------------------------------------------------------- #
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


def float_or_none(value):
    if value is None:
        return None
    value = str(value).strip()
    if value == "" or value.upper() == "NULL":
        return None
    try:
        return float(value)
    except ValueError:
        return None


def sql_val(value):
    """Render a value for LOAD DATA: NULL -> \\N, keep strings quote-safe."""
    if value is None:
        return "\\N"
    if isinstance(value, str):
        value = value.replace("\\", "/").replace('"', "'").strip()
        return value if value else "\\N"
    return value


def nth_weekday(year, month, weekday, n):
    first = dt.date(year, month, 1)
    day = 1 + ((weekday - first.weekday()) % 7) + 7 * (n - 1)
    return dt.date(year, month, day)


def last_weekday(year, month, weekday):
    nxt = dt.date(year + 1, 1, 1) if month == 12 else dt.date(year, month + 1, 1)
    d = nxt - dt.timedelta(days=1)
    while d.weekday() != weekday:
        d -= dt.timedelta(days=1)
    return d


def is_holiday(d):
    fixed = {(1, 1), (7, 4), (11, 11), (12, 25)}
    if (d.month, d.day) in fixed:
        return 1
    movable = {
        nth_weekday(d.year, 1, 0, 3),    # MLK Day (3rd Mon Jan)
        nth_weekday(d.year, 2, 0, 3),    # Presidents Day (3rd Mon Feb)
        last_weekday(d.year, 5, 0),      # Memorial Day (last Mon May)
        nth_weekday(d.year, 9, 0, 1),    # Labor Day (1st Mon Sep)
        nth_weekday(d.year, 10, 0, 2),   # Columbus Day (2nd Mon Oct)
        nth_weekday(d.year, 11, 3, 4),   # Thanksgiving (4th Thu Nov)
    }
    return 1 if d in movable else 0


# --------------------------------------------------------------------------- #
# Download / extraction
# --------------------------------------------------------------------------- #
def ensure_zip(year, month):
    os.makedirs(DATA_DIR, exist_ok=True)
    path = os.path.join(DATA_DIR, f"otp_{year}_{month:02d}.zip")
    if os.path.exists(path) and os.path.getsize(path) > 1_000_000:
        log(f"cached archive {os.path.basename(path)}")
        return path
    url = BTS_URL.format(year=year, month=month)
    log(f"downloading {url}")
    tmp = path + ".part"
    with urllib.request.urlopen(url, timeout=180) as resp, open(tmp, "wb") as out:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)
    os.replace(tmp, path)
    return path


def extract_csv(zip_path, year, month):
    outdir = os.path.join(DATA_DIR, f"{year}_{month:02d}")
    os.makedirs(outdir, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if not names:
            raise RuntimeError(f"no CSV found in {zip_path}")
        member = names[0]
        target = os.path.join(outdir, os.path.basename(member))
        if not os.path.exists(target):
            zf.extract(member, outdir)
            extracted = os.path.join(outdir, member)
            if extracted != target and os.path.exists(extracted):
                os.replace(extracted, target)
    return target


def load_openflights():
    """Return {IATA: (name, city, lat, lon)} from OpenFlights airports.dat."""
    path = os.path.join(DATA_DIR, "airports.dat")
    if not os.path.exists(path):
        log("downloading OpenFlights airports.dat")
        os.makedirs(DATA_DIR, exist_ok=True)
        urllib.request.urlretrieve(OPENFLIGHTS_URL, path)
    mapping = {}
    with open(path, encoding="utf-8", newline="") as fh:
        for row in csv.reader(fh):
            if len(row) < 8:
                continue
            iata = row[4].strip()
            if not iata or iata == "\\N" or len(iata) != 3:
                continue
            mapping[iata] = (
                row[1].strip() or f"{iata} Airport",
                row[2].strip(),
                float_or_none(row[6]),
                float_or_none(row[7]),
            )
    return mapping


# --------------------------------------------------------------------------- #
# CSV + MySQL helpers
# --------------------------------------------------------------------------- #
def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(header)
        writer.writerows([sql_val(v) for v in row] for row in rows)


def split_sql(text):
    statements, buf = [], []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        buf.append(line)
        if stripped.endswith(";"):
            stmt = "\n".join(buf).strip().rstrip(";").strip()
            if stmt:
                statements.append(stmt)
            buf = []
    if buf:
        stmt = "\n".join(buf).strip().rstrip(";").strip()
        if stmt:
            statements.append(stmt)
    return statements


def load_local(conn, table, columns, path):
    cols = ", ".join(f"`{c}`" for c in columns)
    sql = (
        f"LOAD DATA LOCAL INFILE %s INTO TABLE `{table}` "
        f"FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '\"' "
        f"LINES TERMINATED BY '\\n' IGNORE 1 LINES ({cols})"
    )
    with conn.cursor() as cur:
        cur.execute(sql, (path,))


def connect(database=None):
    return pymysql.connect(
        host=DB_HOST, port=DB_PORT, user=DB_USER, password=DB_PASS,
        database=database, local_infile=True, charset="utf8mb4",
        autocommit=False,
    )


def main():
    ap = argparse.ArgumentParser(description="Load BTS on-time data into MySQL.")
    ap.add_argument("--year", type=int, default=2025)
    ap.add_argument("--months", type=int, nargs="+", default=[1, 2, 3])
    args = ap.parse_args()

    csv_paths = []
    for month in args.months:
        zip_path = ensure_zip(args.year, month)
        csv_paths.append(extract_csv(zip_path, args.year, month))
        log(f"month {month:02d} ready: {os.path.basename(csv_paths[-1])}")

    openflights = load_openflights()

    root = connect()
    with root.cursor() as cur:
        cur.execute(f"CREATE DATABASE IF NOT EXISTS `{DB_NAME}` "
                    f"CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
        cur.execute("SET GLOBAL local_infile = 1")
    root.close()

    conn = connect(DB_NAME)
    with conn.cursor() as cur:
        for stmt in split_sql(open(SCHEMA_PATH, encoding="utf-8").read()):
            cur.execute(stmt)
    conn.commit()
    log("schema created")

    # ---- Pass 1: collect dimensions ------------------------------------- #
    airlines, airports, tails, dates = {}, {}, set(), {}
    cancel_codes = dict(DEFAULT_CANCEL_DESC)
    rows_seen = 0

    for path in csv_paths:
        with open(path, encoding="utf-8-sig", newline="", errors="replace") as fh:
            for row in csv.DictReader(fh):
                rows_seen += 1
                code = (row.get("Reporting_Airline") or "").strip()
                if code:
                    airlines.setdefault(code, AIRLINE_NAMES.get(code, code))

                for code_col, city_col, state_col in (
                    ("Origin", "OriginCityName", "OriginState"),
                    ("Dest", "DestCityName", "DestState"),
                ):
                    ac = (row.get(code_col) or "").strip()
                    if ac and ac not in airports:
                        city = (row.get(city_col) or "").strip()
                        state = (row.get(state_col) or "").strip()
                        of_name, of_city, lat, lon = openflights.get(
                            ac, (f"{ac} Airport", "", None, None)
                        )
                        airports[ac] = (of_name, city or of_city, state, lat, lon)

                tail = (row.get("Tail_Number") or "").strip()
                if tail:
                    tails.add(tail)

                fd = (row.get("FlightDate") or "").strip()
                if fd:
                    d = dt.date.fromisoformat(fd[:10])
                    if d not in dates:
                        dates[d] = (d, d.year, d.month, d.day,
                                    d.isoweekday() % 7, is_holiday(d))

                cc = (row.get("CancellationCode") or "").strip()
                if cc:
                    cancel_codes.setdefault(cc, f"Code {cc}")

    log(f"pass 1: {rows_seen:,} rows -> {len(airlines)} airlines, "
        f"{len(airports)} airports, {len(tails):,} aircraft, {len(dates)} dates")

    # ---- Load dimensions ------------------------------------------------- #
    paths = {}
    paths["airline"] = os.path.join(DATA_DIR, "airlines.csv")
    write_csv(paths["airline"], ["carrier_code", "name"],
              ((k, v) for k, v in sorted(airlines.items())))

    paths["airport"] = os.path.join(DATA_DIR, "airports.csv")
    write_csv(paths["airport"], ["airport_code", "name", "city", "state",
                                 "latitude", "longitude"],
              ((k, v[0], v[1], v[2], v[3], v[4])
               for k, v in sorted(airports.items())))

    paths["aircraft"] = os.path.join(DATA_DIR, "aircraft.csv")
    write_csv(paths["aircraft"], ["tail_number"], ((t,) for t in sorted(tails)))

    paths["date_dim"] = os.path.join(DATA_DIR, "dates.csv")
    write_csv(paths["date_dim"],
              ["flight_date", "year", "month", "day_of_month", "day_of_week",
               "is_holiday"],
              (v for _, v in sorted(dates.items())))

    paths["cancellation_code"] = os.path.join(DATA_DIR, "cancellation_codes.csv")
    write_csv(paths["cancellation_code"], ["code", "description"],
              ((k, v) for k, v in sorted(cancel_codes.items())))

    paths["delay_cause_type"] = os.path.join(DATA_DIR, "delay_cause_types.csv")
    write_csv(paths["delay_cause_type"], ["cause_code", "description"],
              ((k, CAUSE_DESC[k]) for k in CAUSE_DESC))

    load_local(conn, "airline", ["carrier_code", "name"], paths["airline"])
    load_local(conn, "airport", ["airport_code", "name", "city", "state",
                                 "latitude", "longitude"], paths["airport"])
    load_local(conn, "aircraft", ["tail_number"], paths["aircraft"])
    load_local(conn, "date_dim", ["flight_date", "year", "month", "day_of_month",
                                  "day_of_week", "is_holiday"], paths["date_dim"])
    load_local(conn, "cancellation_code", ["code", "description"],
               paths["cancellation_code"])
    load_local(conn, "delay_cause_type", ["cause_code", "description"],
               paths["delay_cause_type"])
    conn.commit()
    log("dimensions loaded")

    # ---- Pass 2: write fact CSVs ---------------------------------------- #
    flights_path = os.path.join(DATA_DIR, "flights.csv")
    causes_path = os.path.join(DATA_DIR, "delay_causes.csv")

    flight_cols = [
        "flight_id", "flight_date", "reporting_airline", "tail_number",
        "origin", "dest", "flight_number", "crs_dep_time", "dep_time",
        "dep_delay", "dep_delay_minutes", "arr_time", "arr_delay", "cancelled",
        "cancellation_code", "diverted", "air_time", "taxi_out", "taxi_in",
        "distance",
    ]

    flight_id = 0
    n_causes = 0

    with open(flights_path, "w", newline="", encoding="utf-8") as ff, \
            open(causes_path, "w", newline="", encoding="utf-8") as cf:
        fw = csv.writer(ff, lineterminator="\n")
        cw = csv.writer(cf, lineterminator="\n")
        fw.writerow(flight_cols)
        cw.writerow(["flight_id", "cause_code", "delay_minutes"])

        for path in csv_paths:
            with open(path, encoding="utf-8-sig", newline="",
                      errors="replace") as fh:
                for row in csv.DictReader(fh):
                    flight_id += 1
                    cancelled = int_or_none(row.get("Cancelled")) or 0
                    diverted = int_or_none(row.get("Diverted")) or 0
                    tail = (row.get("Tail_Number") or "").strip() or None
                    cancel_code = (row.get("CancellationCode") or "").strip() or None

                    fw.writerow([sql_val(v) for v in [
                        flight_id,
                        (row.get("FlightDate") or "").strip(),
                        (row.get("Reporting_Airline") or "").strip(),
                        tail,
                        (row.get("Origin") or "").strip(),
                        (row.get("Dest") or "").strip(),
                        int_or_none(row.get("Flight_Number_Reporting_Airline")),
                        int_or_none(row.get("CRSDepTime")),
                        int_or_none(row.get("DepTime")),
                        int_or_none(row.get("DepDelay")),
                        int_or_none(row.get("DepDelayMinutes")),
                        int_or_none(row.get("ArrTime")),
                        int_or_none(row.get("ArrDelay")),
                        cancelled,
                        cancel_code,
                        diverted,
                        int_or_none(row.get("AirTime")),
                        int_or_none(row.get("TaxiOut")),
                        int_or_none(row.get("TaxiIn")),
                        int_or_none(row.get("Distance")),
                    ]])

                    if not cancelled and not diverted:
                        for col, cause_code in DELAY_CAUSES:
                            minutes = int_or_none(row.get(col))
                            if minutes is not None and minutes > 0:
                                cw.writerow([flight_id, cause_code, minutes])
                                n_causes += 1

                    if flight_id % 250_000 == 0:
                        log(f"pass 2: {flight_id:,} flights written")

    log(f"pass 2: {flight_id:,} flights, {n_causes:,} delay-cause rows")

    load_local(conn, "flight", flight_cols, flights_path)
    conn.commit()
    log("flights loaded")

    load_local(conn, "flight_delay_cause",
               ["flight_id", "cause_code", "delay_minutes"], causes_path)
    conn.commit()
    log("delay causes loaded")

    # ---- Summary --------------------------------------------------------- #
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM flight")
        n_flight = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM flight_delay_cause")
        n_fdc = cur.fetchone()[0]
        cur.execute("SELECT MIN(flight_date), MAX(flight_date) FROM flight")
        lo, hi = cur.fetchone()
        cur.execute("SELECT COUNT(*) FROM airport")
        n_airport = cur.fetchone()[0]
    conn.close()

    log("=" * 56)
    log(f"flights        : {n_flight:,}")
    log(f"delay causes   : {n_fdc:,}")
    log(f"airports       : {n_airport:,}")
    log(f"date range     : {lo} .. {hi}")
    log("=" * 56)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
x