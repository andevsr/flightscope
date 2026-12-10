#!/usr/bin/env python3
"""
Run FlightScope physical-design experiments and write a report-ready markdown file.

For each experiment we capture:
  - the query
  - EXPLAIN (tree) and EXPLAIN ANALYZE output
  - measured wall-clock time (best/median of repeated runs)

Experiments:
  E1  Composite index and column order (origin + flight_date)
  E2  ORDER BY: explicit filesort vs index-provided ordering
  E3  Join access path (flight -> airport)
  E4  Selectivity sweep on dep_delay (index range vs full scan)
  E5  Covering index for an aggregate query

Usage: .venv/bin/python run_experiments.py
"""

import os
import statistics
import time

import pymysql

DB_NAME = os.environ.get("DB_NAME", "flightscope")
DB_HOST = os.environ.get("DB_HOST", "127.0.0.1")
DB_PORT = int(os.environ.get("DB_PORT", "3306"))
DB_USER = os.environ.get("DB_USER", "root")
DB_PASS = os.environ.get("DB_PASS", "")
OUT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "experiments_results.md")

RUNS = 3


def connect():
    return pymysql.connect(host=DB_HOST, port=DB_PORT, user=DB_USER,
                           password=DB_PASS, database=DB_NAME, charset="utf8mb4",
                           autocommit=True)


def index_exists(conn, name):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) FROM information_schema.statistics "
            "WHERE table_schema=DATABASE() AND table_name='flight' "
            "AND index_name=%s", (name,))
        return cur.fetchone()[0] > 0


def create_index(conn, name, cols):
    if not index_exists(conn, name):
        with conn.cursor() as cur:
            cur.execute(f"CREATE INDEX `{name}` ON flight ({cols})")


def drop_index(conn, name):
    if index_exists(conn, name):
        with conn.cursor() as cur:
            cur.execute(f"DROP INDEX `{name}` ON flight")


def time_query(conn, sql, params=None):
    times = []
    n_rows = 0
    for _ in range(RUNS):
        with conn.cursor() as cur:
            t0 = time.perf_counter()
            cur.execute(sql, params)
            rows = cur.fetchall()
            times.append((time.perf_counter() - t0) * 1000.0)
            n_rows = len(rows)
    return {
        "best_ms": min(times),
        "median_ms": statistics.median(times),
        "rows": n_rows,
    }


def explain_tree(conn, sql, params=None):
    with conn.cursor() as cur:
        cur.execute("EXPLAIN FORMAT=TREE " + sql, params)
        return "\n".join(r[0] for r in cur.fetchall())


def explain_analyze(conn, sql, params=None):
    with conn.cursor() as cur:
        cur.execute("EXPLAIN ANALYZE " + sql, params)
        return "\n".join(r[0] for r in cur.fetchall())


def run_variant(conn, lines, label, sql, params=None):
    t = time_query(conn, sql, params)
    lines.append(f"**{label}** — best {t['best_ms']:.1f} ms "
                 f"(median {t['median_ms']:.1f} ms), {t['rows']} row(s)\n")
    lines.append("```")
    lines.append(explain_analyze(conn, sql, params))
    lines.append("```\n")
    return t


def main():
    conn = connect()
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*), MIN(flight_date), MAX(flight_date) FROM flight")
        n_flights, lo, hi = cur.fetchone()
    lines = [
        "# FlightScope — Physical-Design Experiment Results",
        "",
        f"Data window: {lo} .. {hi} ({n_flights:,} flights).",
        f"Timing: best/median of {RUNS} runs, wall clock, via Python.",
        "",
    ]

    # ---------------------------------------------------------------- E1
    lines.append("## E1 — Composite index and column order\n")

    # E1a: equality on both columns -> composite index should win clearly.
    lines.append("### E1a — Equality on origin AND date (single day)\n")
    lines.append("**Question:** Flights from one origin on a specific day.\n")
    e1a_sql = (
        "SELECT COUNT(*) AS n, ROUND(AVG(dep_delay),2) AS avg_dep_delay "
        "FROM flight WHERE origin = 'ATL' AND flight_date = '2025-02-15'"
    )
    lines.append("```sql\n" + e1a_sql + "\n```\n")
    drop_index(conn, "idx_origin_date")
    drop_index(conn, "idx_date_origin")
    run_variant(conn, lines, "Baseline (FK indexes only: idx_origin, idx_flight_date)",
                e1a_sql)
    create_index(conn, "idx_origin_date", "origin, flight_date")
    run_variant(conn, lines, "With INDEX(origin, flight_date)", e1a_sql)
    drop_index(conn, "idx_origin_date")
    create_index(conn, "idx_date_origin", "flight_date, origin")
    run_variant(conn, lines, "With INDEX(flight_date, origin)", e1a_sql)
    drop_index(conn, "idx_date_origin")

    # E1b: equality + range -> note optimizer may still prefer single-column index.
    lines.append("### E1b — Equality on origin + a one-month date range\n")
    lines.append("**Question:** Flights from one origin within a month.\n")
    e1b_sql = (
        "SELECT COUNT(*) AS n, ROUND(AVG(dep_delay),2) AS avg_dep_delay "
        "FROM flight WHERE origin = 'ORD' "
        "AND flight_date BETWEEN '2025-02-01' AND '2025-02-28'"
    )
    lines.append("```sql\n" + e1b_sql + "\n```\n")
    run_variant(conn, lines, "Baseline (FK indexes only)", e1b_sql)
    create_index(conn, "idx_origin_date", "origin, flight_date")
    run_variant(conn, lines, "With INDEX(origin, flight_date)", e1b_sql)
    drop_index(conn, "idx_origin_date")
    create_index(conn, "idx_date_origin", "flight_date, origin")
    run_variant(conn, lines, "With INDEX(flight_date, origin)", e1b_sql)
    drop_index(conn, "idx_date_origin")

    # ---------------------------------------------------------------- E2
    lines.append("## E2 — ORDER BY: filesort vs index-provided ordering\n")
    lines.append("**Question:** The 50 most-delayed flights (departure delay > 0).\n")
    e2_sql = (
        "SELECT flight_id, dep_delay FROM flight "
        "WHERE dep_delay > 0 ORDER BY dep_delay DESC LIMIT 50"
    )
    lines.append("```sql\n" + e2_sql + "\n```\n")
    drop_index(conn, "idx_dep_delay")
    run_variant(conn, lines, "Baseline (no index on dep_delay)", e2_sql)
    create_index(conn, "idx_dep_delay", "dep_delay")
    run_variant(conn, lines, "With INDEX(dep_delay)", e2_sql)

    # ---------------------------------------------------------------- E3
    lines.append("## E3 — Join access path (flight -> airport)\n")
    lines.append("**Question:** Total flights by origin city for March 2025.\n")
    e3_sql = (
        "SELECT ap.city, COUNT(*) AS flights FROM flight f "
        "JOIN airport ap ON ap.airport_code = f.origin "
        "WHERE f.flight_date BETWEEN '2025-03-01' AND '2025-03-31' "
        "GROUP BY ap.city ORDER BY flights DESC LIMIT 10"
    )
    lines.append("```sql\n" + e3_sql + "\n```\n")
    run_variant(conn, lines, "Default plan (FK index on origin)", e3_sql)

    # ---------------------------------------------------------------- E4
    lines.append("## E4 — Selectivity sweep on dep_delay\n")
    lines.append("**Question:** How many flights exceed a delay threshold? "
                 "As the threshold rises, fewer rows qualify.\n")
    e4_sql = "SELECT COUNT(*) FROM flight WHERE dep_delay > %s"
    lines.append("```sql\n" + e4_sql + "\n```\n")
    thresholds = [1, 5, 15, 60, 180, 600]

    drop_index(conn, "idx_dep_delay")
    lines.append("### Baseline (no index on dep_delay)\n")
    base = {}
    for th in thresholds:
        t = time_query(conn, e4_sql, (th,))
        base[th] = t["best_ms"]
        lines.append(f"- threshold `> {th}`: {t['best_ms']:.1f} ms")

    create_index(conn, "idx_dep_delay", "dep_delay")
    lines.append("\n### With INDEX(dep_delay)\n")
    indexed = {}
    for th in thresholds:
        t = time_query(conn, e4_sql, (th,))
        indexed[th] = t["best_ms"]
        lines.append(f"- threshold `> {th}`: {t['best_ms']:.1f} ms")

    lines.append("\n### Plan at a highly selective threshold (> 600)\n")
    lines.append("```")
    lines.append(explain_analyze(conn, e4_sql, (600,)))
    lines.append("```\n")
    lines.append("### Plan at a low-selectivity threshold (> 1)\n")
    lines.append("```")
    lines.append(explain_analyze(conn, e4_sql, (1,)))
    lines.append("```\n")
    drop_index(conn, "idx_dep_delay")

    # ---------------------------------------------------------------- E5
    lines.append("## E5 — Covering index for an aggregate query\n")
    lines.append("**Question:** Flights per origin airport for the full year.\n")
    e5_sql = (
        "SELECT origin, COUNT(*) AS flights FROM flight "
        "WHERE flight_date BETWEEN '2025-01-01' AND '2025-12-31' "
        "GROUP BY origin ORDER BY flights DESC"
    )
    lines.append("```sql\n" + e5_sql + "\n```\n")
    drop_index(conn, "idx_date_origin")
    run_variant(conn, lines, "Baseline (separate single-column indexes)", e5_sql)
    create_index(conn, "idx_date_origin", "flight_date, origin")
    run_variant(conn, lines, "With covering INDEX(flight_date, origin)", e5_sql)
    drop_index(conn, "idx_date_origin")

    conn.close()

    with open(OUT_PATH, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    print(f"[experiments] wrote {OUT_PATH}")
    print(f"[experiments] E4 baseline: {base}")
    print(f"[experiments] E4 indexed : {indexed}")


if __name__ == "__main__":
    main()
