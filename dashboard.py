import os
import sqlite3

import pandas as pd
import plotly.express as px
import streamlit as st
from seed_data import seed

DB_PATH = "test_results.db"

if not os.path.exists(DB_PATH):
    seed()

st.set_page_config(page_title="Pipeline Dashboard", layout="wide", page_icon="🎭")
st.title("Playwright Pipeline Dashboard")


@st.cache_data(ttl=30)
def load_data():
    conn = sqlite3.connect(DB_PATH)
    runs = pd.read_sql_query("SELECT * FROM pipeline_runs ORDER BY timestamp", conn)
    tests = pd.read_sql_query(
        """
        SELECT tr.*, pr.pipeline_name, pr.branch, pr.timestamp
        FROM test_results tr
        JOIN pipeline_runs pr ON tr.pipeline_run_id = pr.id
        """,
        conn,
    )
    conn.close()
    runs["timestamp"] = pd.to_datetime(runs["timestamp"])
    tests["timestamp"] = pd.to_datetime(tests["timestamp"])
    return runs, tests


runs, tests = load_data()

# ── Sidebar filters ────────────────────────────────────────────────────────────
st.sidebar.header("Filtri")

pipeline_options = ["Tutte"] + sorted(runs["pipeline_name"].unique().tolist())
pipeline_filter = st.sidebar.selectbox("Pipeline", pipeline_options)

branch_options = ["Tutti"] + sorted(runs["branch"].unique().tolist())
branch_filter = st.sidebar.selectbox("Branch", branch_options)

constant_threshold = st.sidebar.slider("Soglia Constant Failures (%)", 10, 90, 60, step=5)

runs_f = runs.copy()
tests_f = tests.copy()

if pipeline_filter != "Tutte":
    runs_f = runs_f[runs_f["pipeline_name"] == pipeline_filter]
    tests_f = tests_f[tests_f["pipeline_name"] == pipeline_filter]

if branch_filter != "Tutti":
    runs_f = runs_f[runs_f["branch"] == branch_filter]
    tests_f = tests_f[tests_f["branch"] == branch_filter]

# ── KPI cards ──────────────────────────────────────────────────────────────────
total_runs = len(runs_f)
pass_rate = (runs_f["status"] == "passed").mean() * 100 if total_runs else 0
total_failures = (tests_f["status"] == "failed").sum()

total_per_test = tests_f.groupby("test_title").size()
failed_per_test = tests_f[tests_f["status"] == "failed"].groupby("test_title").size()
fail_rates = (failed_per_test / total_per_test * 100).dropna()
constant_count = (fail_rates >= constant_threshold).sum()

col1, col2, col3, col4 = st.columns(4)
col1.metric("Run Totali", total_runs)
col2.metric("Pass Rate", f"{pass_rate:.1f}%", delta=f"{pass_rate - 80:.1f}% vs target")
col3.metric("Test Falliti (totale)", int(total_failures))
col4.metric(f"Constant Failures (≥{constant_threshold}%)", int(constant_count))

st.divider()

# ── Pass rate nel tempo ────────────────────────────────────────────────────────
st.subheader("Andamento Pass Rate (% test passati per giorno)")

tests_daily = tests_f.copy()
tests_daily["date"] = tests_daily["timestamp"].dt.date
tests_daily["passed_n"] = (tests_daily["status"] == "passed").astype(int)

group_cols = ["date"] if pipeline_filter != "Tutte" else ["date", "pipeline_name"]
daily = (
    tests_daily.groupby(group_cols)
    .agg(test_count=("id", "count"), passed=("passed_n", "sum"))
    .reset_index()
)
daily["pass_rate"] = daily["passed"] / daily["test_count"] * 100

color_arg = None if pipeline_filter != "Tutte" else "pipeline_name"
fig_trend = px.line(
    daily,
    x="date",
    y="pass_rate",
    color=color_arg,
    markers=True,
    labels={"pass_rate": "Pass Rate (%)", "date": "Data", "pipeline_name": "Pipeline"},
)
fig_trend.add_hline(y=80, line_dash="dash", line_color="orange", annotation_text="Target 80%")
fig_trend.update_layout(yaxis_range=[0, 105])
st.plotly_chart(fig_trend, use_container_width=True)

st.divider()

col_l, col_r = st.columns(2)

# ── Top failing tests ──────────────────────────────────────────────────────────
with col_l:
    st.subheader("Top 10 Test più Falliti")

    top_fails = (
        tests_f[tests_f["status"] == "failed"]
        .groupby("test_title")
        .size()
        .reset_index(name="failures")
        .sort_values("failures", ascending=False)
        .head(10)
    )

    fig_top = px.bar(
        top_fails,
        x="failures",
        y="test_title",
        orientation="h",
        color="failures",
        color_continuous_scale="Reds",
        labels={"failures": "N° Fallimenti", "test_title": "Test"},
    )
    fig_top.update_layout(yaxis={"categoryorder": "total ascending"}, coloraxis_showscale=False)
    st.plotly_chart(fig_top, use_container_width=True)

# ── Constant failures ──────────────────────────────────────────────────────────
with col_r:
    st.subheader(f"Constant Failures (≥ {constant_threshold}% fail rate)")

    fail_rate_df = fail_rates.reset_index()
    fail_rate_df.columns = ["test_title", "fail_rate"]
    constant_df = fail_rate_df[fail_rate_df["fail_rate"] >= constant_threshold].sort_values(
        "fail_rate", ascending=False
    )

    if constant_df.empty:
        st.info("Nessun constant failure rilevato con questa soglia.")
    else:
        fig_const = px.bar(
            constant_df,
            x="fail_rate",
            y="test_title",
            orientation="h",
            color="fail_rate",
            color_continuous_scale="OrRd",
            range_color=[constant_threshold, 100],
            labels={"fail_rate": "Fail Rate (%)", "test_title": "Test"},
        )
        fig_const.update_layout(
            yaxis={"categoryorder": "total ascending"}, coloraxis_showscale=False
        )
        st.plotly_chart(fig_const, use_container_width=True)

st.divider()

col_l2, col_r2 = st.columns(2)

# ── Distribuzione errori ───────────────────────────────────────────────────────
with col_l2:
    st.subheader("Distribuzione Errori")

    errors_df = (
        tests_f[tests_f["error_message"].notna()]
        .groupby("error_message")
        .size()
        .reset_index(name="count")
        .sort_values("count", ascending=False)
    )

    fig_err = px.pie(
        errors_df,
        values="count",
        names="error_message",
        hole=0.4,
    )
    fig_err.update_traces(textposition="inside", textinfo="percent+label")
    st.plotly_chart(fig_err, use_container_width=True)

# ── Durata media per test ──────────────────────────────────────────────────────
with col_r2:
    st.subheader("Durata Media per Test File")

    duration_df = (
        tests_f.groupby("test_file")["duration_ms"]
        .mean()
        .reset_index()
        .rename(columns={"duration_ms": "avg_duration_ms"})
        .sort_values("avg_duration_ms", ascending=False)
    )
    duration_df["avg_duration_s"] = duration_df["avg_duration_ms"] / 1000

    fig_dur = px.bar(
        duration_df,
        x="avg_duration_s",
        y="test_file",
        orientation="h",
        labels={"avg_duration_s": "Durata Media (s)", "test_file": "File"},
        color="avg_duration_s",
        color_continuous_scale="Blues",
    )
    fig_dur.update_layout(yaxis={"categoryorder": "total ascending"}, coloraxis_showscale=False)
    st.plotly_chart(fig_dur, use_container_width=True)

st.divider()

# ── Tabella dettaglio constant failures ────────────────────────────────────────
if not constant_df.empty:
    st.subheader("Dettaglio Constant Failures")
    detail = constant_df.copy()
    detail["fail_rate"] = detail["fail_rate"].round(1).astype(str) + "%"
    st.dataframe(detail.reset_index(drop=True), use_container_width=True)
