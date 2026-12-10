#!/usr/bin/env python3

import datetime as dt
import os
import warnings

import pandas as pd
import pymysql
import streamlit as st


DB = {
    "host": os.environ.get("DB_HOST", "127.0.0.1"),
    "port": int(os.environ.get("DB_PORT", "3306")),
    "user": os.environ.get("DB_USER", "root"),
    "password": os.environ.get("DB_PASS", ""),
    "database": os.environ.get("DB_NAME", "flightscope"),
    "charset": "utf8mb4",
}

st.set_page_config(page_title="FlightScope", page_icon="✈️", layout="wide")


@st.cache_data(ttl=300, show_spinner=False)
def run(sql: str, params: tuple = ()) -> pd.DataFrame:
    conn = pymysql.connect(**DB)
    try:
        return pd.read_sql(sql, conn, params=params)
    finally:
        conn.close()


def base_where(start, end, carriers, origin, alias="f"):
    clauses = [f"{alias}.flight_date BETWEEN %s AND %s"]
    params = [start, end]
    if carriers:
        marks = ", ".join(["%s"] * len(carriers))
        clauses.append(f"{alias}.reporting_airline IN ({marks})")
        params.extend(carriers)
    if origin and origin != "All":
        clauses.append(f"{alias}.origin = %s")
        params.append(origin)
    return " AND ".join(clauses), params


# --------------------------------------------------------------------------- #
# Sidebar filters
# --------------------------------------------------------------------------- #
st.sidebar.title("✈️ FlightScope")
st.sidebar.caption("U.S. flight on-time performance — BTS, Q1 2025")

airlines = run("SELECT carrier_code, name FROM airline ORDER BY name")
airports = run("SELECT airport_code, city FROM airport ORDER BY airport_code")

min_date, max_date = run(
    "SELECT MIN(flight_date) AS lo, MAX(flight_date) AS hi FROM flight"
).iloc[0]

date_range = st.sidebar.date_input(
    "Date range",
    value=(min_date, max_date),
    min_value=min_date,
    max_value=max_date,
)
start_date, end_date = (date_range if len(date_range) == 2
                        else (min_date, max_date))

carrier_names = dict(zip(airlines["carrier_code"], airlines["name"]))
selected_carriers = st.sidebar.multiselect(
    "Carriers (all if empty)",
    options=list(carrier_names.keys()),
    format_func=lambda c: f"{c} — {carrier_names[c]}",
)

origin_choice = st.sidebar.selectbox(
    "Origin airport",
    options=["All"] + airports["airport_code"].tolist(),
    format_func=lambda a: "All airports" if a == "All"
    else f"{a} — {airports.loc[airports.airport_code == a, 'city'].iloc[0]}",
)

delay_threshold = st.sidebar.slider(
    "Delay threshold (minutes) — used in Delay Explorer",
    min_value=0, max_value=180, value=30, step=5,
)

where, params = base_where(start_date, end_date, selected_carriers, origin_choice)
p = tuple(params)

st.title("FlightScope")
st.caption("Data: BTS Reporting Carrier On-Time Performance — "
           f"{min_date} to {max_date} (1,645,503 flights).")

# --------------------------------------------------------------------------- #
# Overview metrics
# --------------------------------------------------------------------------- #
overview = run(
    f"""
    SELECT COUNT(*) AS flights,
           SUM(f.cancelled) AS cancellations,
           ROUND(100 * SUM(CASE WHEN f.cancelled = 0 AND f.arr_delay < 15
                                THEN 1 ELSE 0 END)
                 / NULLIF(SUM(CASE WHEN f.cancelled = 0 THEN 1 ELSE 0 END), 0),
                 2) AS pct_on_time,
           ROUND(AVG(CASE WHEN f.cancelled = 0 THEN f.dep_delay END), 2)
                 AS avg_dep_delay
    FROM flight f
    WHERE {where}
    """,
    p,
)

c1, c2, c3, c4 = st.columns(4)
c1.metric("Flights", f"{int(overview.loc[0, 'flights']):,}")
c2.metric("Cancellations", f"{int(overview.loc[0, 'cancellations'] or 0):,}")
c3.metric("On-time arrivals", f"{overview.loc[0, 'pct_on_time']}%")
c4.metric("Avg departure delay", f"{overview.loc[0, 'avg_dep_delay']} min")

st.divider()

tabs = st.tabs([
    "By carrier", "Routes", "Delay causes", "Monthly trend",
    "Airports", "Time of day", "Cancellations", "Delay explorer",
])

# ---- By carrier (Q1) ------------------------------------------------------ #
with tabs[0]:
    st.subheader("On-time performance by carrier")
    st.caption("Which airlines keep their schedules best?")
    df = run(
        f"""
        SELECT f.reporting_airline AS carrier, a.name AS airline,
               COUNT(*) AS flights,
               ROUND(AVG(f.dep_delay), 2) AS avg_dep_delay,
               ROUND(100 * SUM(f.arr_delay < 15) / COUNT(*), 2) AS pct_on_time
        FROM flight f
        JOIN airline a ON a.carrier_code = f.reporting_airline
        WHERE {where} AND f.cancelled = 0
        GROUP BY f.reporting_airline, a.name
        ORDER BY pct_on_time DESC
        """,
        p,
    )
    st.dataframe(df, width="stretch", hide_index=True)
    st.bar_chart(df, x="airline", y="pct_on_time", height=320)

# ---- Routes (Q2) ---------------------------------------------------------- #
with tabs[1]:
    st.subheader("Busiest routes and their delays")
    df = run(
        f"""
        SELECT f.origin, f.dest, COUNT(*) AS flights,
               ROUND(AVG(f.dep_delay), 2) AS avg_dep_delay,
               ROUND(AVG(f.distance), 1) AS avg_distance_mi
        FROM flight f
        WHERE {where} AND f.cancelled = 0
        GROUP BY f.origin, f.dest
        ORDER BY flights DESC
        LIMIT 20
        """,
        p,
    )
    left, right = st.columns([3, 2])
    left.dataframe(df, width="stretch", hide_index=True)
    right.bar_chart(df.head(10), x="origin", y="flights", height=420)

# ---- Delay causes (Q3) ---------------------------------------------------- #
with tabs[2]:
    st.subheader("Dominant delay causes")
    st.caption("Total minutes of delay attributed to each cause.")
    df = run(
        f"""
        SELECT dct.description AS cause,
               SUM(fdc.delay_minutes) AS total_minutes,
               COUNT(DISTINCT fdc.flight_id) AS affected_flights
        FROM flight_delay_cause fdc
        JOIN flight f ON f.flight_id = fdc.flight_id
        JOIN delay_cause_type dct ON dct.cause_code = fdc.cause_code
        WHERE {where}
        GROUP BY dct.description
        ORDER BY total_minutes DESC
        """,
        p,
    )
    st.dataframe(df, width="stretch", hide_index=True)
    st.bar_chart(df, x="cause", y="total_minutes", height=320)

# ---- Monthly trend (Q4) --------------------------------------------------- #
with tabs[3]:
    st.subheader("Monthly delay trend")
    df = run(
        f"""
        SELECT d.year, d.month, COUNT(*) AS flights,
               ROUND(AVG(f.dep_delay), 2) AS avg_dep_delay,
               ROUND(100 * SUM(f.dep_delay >= 15) / COUNT(*), 2) AS pct_delayed_15
        FROM flight f
        JOIN date_dim d ON d.flight_date = f.flight_date
        WHERE {where} AND f.cancelled = 0
        GROUP BY d.year, d.month
        ORDER BY d.year, d.month
        """,
        p,
    )
    df["period"] = df["year"].astype(str) + "-" + df["month"].astype(str).str.zfill(2)
    st.dataframe(df, width="stretch", hide_index=True)
    st.line_chart(df, x="period", y=["avg_dep_delay", "pct_delayed_15"], height=320)

# ---- Airports (Q5) -------------------------------------------------------- #
with tabs[4]:
    st.subheader("Airports with the worst delay rate")
    st.caption("Only airports with at least 500 flights in the selected scope.")
    df = run(
        f"""
        SELECT f.origin, ap.city, ap.state, COUNT(*) AS flights,
               ROUND(100 * SUM(f.dep_delay >= 15) / COUNT(*), 2) AS pct_dep_delayed_15
        FROM flight f
        JOIN airport ap ON ap.airport_code = f.origin
        WHERE {where} AND f.cancelled = 0
        GROUP BY f.origin, ap.city, ap.state
        HAVING COUNT(*) >= 2000
        ORDER BY pct_dep_delayed_15 DESC
        LIMIT 20
        """,
        p,
    )
    st.dataframe(df, width="stretch", hide_index=True)
    st.bar_chart(df, x="origin", y="pct_dep_delayed_15", height=320)

# ---- Time of day (Q6) ----------------------------------------------------- #
with tabs[5]:
    st.subheader("Effect of departure hour on delays")
    df = run(
        f"""
        SELECT MOD(FLOOR(f.crs_dep_time / 100), 24) AS dep_hour,
               COUNT(*) AS flights,
               ROUND(AVG(f.dep_delay), 2) AS avg_dep_delay,
               ROUND(100 * SUM(f.dep_delay >= 15) / COUNT(*), 2) AS pct_delayed_15
        FROM flight f
        WHERE {where} AND f.cancelled = 0 AND f.crs_dep_time IS NOT NULL
        GROUP BY dep_hour
        ORDER BY dep_hour
        """,
        p,
    )
    st.dataframe(df, width="stretch", hide_index=True)
    st.line_chart(df, x="dep_hour", y="avg_dep_delay", height=320)

# ---- Cancellations (Q7) --------------------------------------------------- #
with tabs[6]:
    st.subheader("Cancellations by airport and reason")
    df = run(
        f"""
        SELECT f.origin, cc.description AS reason, COUNT(*) AS cancellations
        FROM flight f
        JOIN cancellation_code cc ON cc.code = f.cancellation_code
        WHERE {where} AND f.cancelled = 1
        GROUP BY f.origin, cc.description
        ORDER BY cancellations DESC
        LIMIT 20
        """,
        p,
    )
    st.dataframe(df, width="stretch", hide_index=True)
    st.bar_chart(df, x="origin", y="cancellations", height=320)

# ---- Delay explorer ------------------------------------------------------- #
with tabs[7]:
    st.subheader(f"Flights delayed at least {delay_threshold} minutes")
    df = run(
        f"""
        SELECT f.flight_date, f.reporting_airline, f.origin, f.dest,
               f.dep_delay, f.arr_delay
        FROM flight f
        WHERE {where} AND f.dep_delay >= %s
        ORDER BY f.dep_delay DESC
        LIMIT 200
        """,
        p + (delay_threshold,),
    )
    if df.empty:
        st.info("No flights match the current filters.")
    else:
        st.dataframe(df, width="stretch", hide_index=True)
        st.bar_chart(
            df.groupby("reporting_airline")["dep_delay"].max()
              .reset_index().sort_values("dep_delay", ascending=False),
            x="reporting_airline", y="dep_delay", height=300,
        )
