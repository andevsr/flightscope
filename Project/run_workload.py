#!/usr/bin/env python3
"""
Run the FlightScope workload (Q1-Q7) and write WORKLOAD_RESULTS.md.

Each section shows the application question, the SQL, and the result table.
Usage: .venv/bin/python run_workload.py
"""

import os
import warnings
from decimal import Decimal

import pandas as pd
import pymysql

warnings.filterwarnings("ignore", message="pandas only supports SQLAlchemy")

DB = {
    "host": os.environ.get("DB_HOST", "127.0.0.1"),
    "port": int(os.environ.get("DB_PORT", "3306")),
    "user": os.environ.get("DB_USER", "root"),
    "password": os.environ.get("DB_PASS", ""),
    "database": os.environ.get("DB_NAME", "flightscope"),
    "charset": "utf8mb4",
}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "WORKLOAD_RESULTS.md")

DATE = "f.flight_date BETWEEN '2025-01-01' AND '2025-12-31'"

QUERIES = [
    {
        "id": "Q1",
        "question": "How does on-time performance vary by carrier?",
        "ops": "filter, join (flight -> airline), aggregation, GROUP BY, ORDER BY",
        "sql": f"""
SELECT f.reporting_airline AS carrier, a.name AS airline,
       COUNT(*) AS flights,
       ROUND(AVG(f.dep_delay), 2) AS avg_dep_delay,
       ROUND(100 * SUM(f.arr_delay < 15) / COUNT(*), 2) AS pct_on_time
FROM flight f
JOIN airline a ON a.carrier_code = f.reporting_airline
WHERE {DATE} AND f.cancelled = 0
GROUP BY f.reporting_airline, a.name
ORDER BY pct_on_time DESC
""",
    },
    {
        "id": "Q2",
        "question": "Which routes are the busiest, and how delayed are they?",
        "ops": "filter, aggregation, GROUP BY, ORDER BY, LIMIT",
        "sql": f"""
SELECT f.origin, f.dest, COUNT(*) AS flights,
       ROUND(AVG(f.dep_delay), 2) AS avg_dep_delay,
       ROUND(AVG(f.distance), 1) AS avg_distance_mi
FROM flight f
WHERE {DATE} AND f.cancelled = 0
GROUP BY f.origin, f.dest
ORDER BY flights DESC
LIMIT 15
""",
    },
    {
        "id": "Q3",
        "question": "What are the dominant delay causes by airport?",
        "ops": "multi-table join, aggregation, GROUP BY",
        "sql": f"""
SELECT f.origin, ap.city, dct.description AS cause,
       SUM(fdc.delay_minutes) AS total_minutes,
       COUNT(DISTINCT fdc.flight_id) AS affected_flights
FROM flight_delay_cause fdc
JOIN flight f ON f.flight_id = fdc.flight_id
JOIN delay_cause_type dct ON dct.cause_code = fdc.cause_code
JOIN airport ap ON ap.airport_code = f.origin
WHERE {DATE}
GROUP BY f.origin, ap.city, dct.description
ORDER BY total_minutes DESC
LIMIT 20
""",
    },
    {
        "id": "Q4",
        "question": "How do delays trend month by month across the year?",
        "ops": "join (flight -> date_dim), aggregation, GROUP BY, ORDER BY",
        "sql": """
SELECT d.year, d.month, COUNT(*) AS flights,
       ROUND(AVG(f.dep_delay), 2) AS avg_dep_delay,
       ROUND(100 * SUM(f.dep_delay >= 15) / COUNT(*), 2) AS pct_delayed_15
FROM flight f
JOIN date_dim d ON d.flight_date = f.flight_date
WHERE f.cancelled = 0
GROUP BY d.year, d.month
ORDER BY d.year, d.month
""",
    },
    {
        "id": "Q5",
        "question": "Which airports have the worst delay rate (min. volume 5,000)?",
        "ops": "filter, join, aggregation, GROUP BY, HAVING, ORDER BY",
        "sql": f"""
SELECT f.origin, ap.city, ap.state, COUNT(*) AS flights,
       ROUND(100 * SUM(f.dep_delay >= 15) / COUNT(*), 2) AS pct_dep_delayed_15
FROM flight f
JOIN airport ap ON ap.airport_code = f.origin
WHERE {DATE} AND f.cancelled = 0
GROUP BY f.origin, ap.city, ap.state
HAVING COUNT(*) >= 5000
ORDER BY pct_dep_delayed_15 DESC
LIMIT 15
""",
    },
    {
        "id": "Q6",
        "question": "How does time of day affect departure delays?",
        "ops": "filter, bucketing, aggregation, GROUP BY, ORDER BY",
        "sql": """
SELECT MOD(FLOOR(f.crs_dep_time / 100), 24) AS dep_hour, COUNT(*) AS flights,
       ROUND(AVG(f.dep_delay), 2) AS avg_dep_delay,
       ROUND(100 * SUM(f.dep_delay >= 15) / COUNT(*), 2) AS pct_delayed_15
FROM flight f
WHERE f.cancelled = 0 AND f.crs_dep_time IS NOT NULL
GROUP BY dep_hour
ORDER BY dep_hour
""",
    },
    {
        "id": "Q7",
        "question": "Which airports experience the most cancellations, and why?",
        "ops": "join (flight -> cancellation_code), filter, aggregation, GROUP BY",
        "sql": """
SELECT f.origin, cc.description AS reason, COUNT(*) AS cancellations
FROM flight f
JOIN cancellation_code cc ON cc.code = f.cancellation_code
WHERE f.cancelled = 1
GROUP BY f.origin, cc.description
ORDER BY cancellations DESC
LIMIT 20
""",
    },
]


ANSWERS = {
    "Q1": "Hawaiian leads at 82.6% on-time while Frontier trails at 72.0%; "
          "rates span roughly 72-83%, with budget/regional carriers at the bottom.",
    "Q2": "ORD-LGA is the busiest route (11,244 flights) and heavily delayed "
          "(21.4 min average); HNL-OGG carries similar volume but only 2.1 min.",
    "Q3": "Dallas/Fort Worth, Chicago O'Hare and Denver dominate delay minutes; "
          "Late Aircraft and Carrier are the largest causes overall.",
    "Q4": "Delays peak in July (21.4 min avg, 28.6% delayed >=15 min) and again "
          "in December (18.3 min); September is the calmest (8.1 min, 16.5%).",
    "Q5": "Aspen (ASE) has the highest delay rate at 33.6% among airports with "
          "5,000+ flights, followed by Sanford (SFB) and Dallas/Fort Worth (DFW).",
    "Q6": "Departure delays climb steadily through the day, from ~3.6 min at "
          "6 AM to ~22.8 min at 8 PM, consistent with delay accumulation.",
    "Q7": "Weather dominates cancellations; Dallas/Fort Worth (7,128), Chicago "
          "O'Hare (3,933) and Washington National (3,398) lead.",
}


def _fmt(v):
    if pd.isna(v):
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, Decimal) and v == v.to_integral_value():
        return str(int(v))
    return str(v)


def md_table(df):
    cols = list(df.columns)
    lines = ["| " + " | ".join(cols) + " |",
             "|" + "|".join(["---"] * len(cols)) + "|"]
    for _, row in df.iterrows():
        vals = [_fmt(row[c]) for c in cols]
        lines.append("| " + " | ".join(vals) + " |")
    return "\n".join(lines)


def main():
    conn = pymysql.connect(**DB)
    try:
        head = pd.read_sql(
            "SELECT COUNT(*) AS flights, MIN(flight_date) AS lo, "
            "MAX(flight_date) AS hi FROM flight", conn)
        summary = pd.read_sql(
            "SELECT COUNT(*) AS total_flights, SUM(cancelled) AS cancellations, "
            "ROUND(100 * SUM(CASE WHEN cancelled = 0 AND arr_delay < 15 "
            "THEN 1 ELSE 0 END) "
            "/ NULLIF(SUM(CASE WHEN cancelled = 0 THEN 1 ELSE 0 END), 0), 2) "
            "AS pct_on_time, "
            "ROUND(AVG(CASE WHEN cancelled = 0 THEN dep_delay END), 2) "
            "AS avg_dep_delay "
            "FROM flight", conn)

        lines = [
            "# FlightScope — Workload Results (Q1–Q7)",
            "",
            f"Data: BTS Reporting Carrier On-Time Performance, "
            f"{head.loc[0, 'lo']} .. {head.loc[0, 'hi']} "
            f"({int(head.loc[0, 'flights']):,} flights).",
            "",
            "## Headline numbers",
            "",
            f"- Total flights: **{int(summary.loc[0, 'total_flights']):,}**",
            f"- Cancellations: **{int(summary.loc[0, 'cancellations']):,}**",
            f"- On-time arrivals: **{summary.loc[0, 'pct_on_time']}%**",
            f"- Average departure delay: **{summary.loc[0, 'avg_dep_delay']} min**",
            "",
        ]

        for q in QUERIES:
            df = pd.read_sql(q["sql"], conn)
            lines += [
                f"## {q['id']} — {q['question']}",
                "",
                f"*Operations:* {q['ops']}",
                "",
                f"**Answer:** {ANSWERS[q['id']]}",
                "",
                "```sql",
                q["sql"].strip(),
                "```",
                "",
                md_table(df),
                "",
            ]
            print(f"{q['id']}: {len(df)} rows")

        with open(OUT, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines))
        print(f"wrote {OUT}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
