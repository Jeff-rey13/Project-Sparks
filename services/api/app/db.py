"""DuckDB storage: schema (PRD section 8) and connection helper."""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import duckdb

DATA_DIR = Path(os.environ.get("NOONGUARD_DATA_DIR", Path(__file__).resolve().parents[3] / "data"))
DB_PATH = Path(os.environ.get("NOONGUARD_DB", DATA_DIR / "noonguard.duckdb"))

_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS noon_reports (
    report_id INTEGER PRIMARY KEY, source VARCHAR, report_date DATE, voyage_id VARCHAR,
    leg_status VARCHAR, lat DOUBLE, lon DOUBLE, distance_nm DOUBLE, steaming_hours DOUBLE,
    speed_kn DOUBLE, me_fuel_t DOUBLE, ae_fuel_t DOUBLE, fuel_type VARCHAR, rob_t DOUBLE,
    bunkers_received_t DOUBLE, beaufort INTEGER, wave_height_m DOUBLE, draft_mean_m DOUBLE,
    me_load_pct DOUBLE, rpm DOUBLE, remarks VARCHAR, status VARCHAR DEFAULT 'ok'
);
CREATE TABLE IF NOT EXISTS voyages (
    voyage_id VARCHAR PRIMARY KEY, from_port VARCHAR, to_port VARCHAR, start_date DATE,
    end_date DATE, condition VARCHAR, cargo_t DOUBLE
);
CREATE TABLE IF NOT EXISTS findings (
    finding_id INTEGER, report_id INTEGER, rule_id VARCHAR, severity VARCHAR,
    message VARCHAR, values_json VARCHAR
);
CREATE TABLE IF NOT EXISTS analysis_daily (
    report_id INTEGER, expected_fuel_t DOUBLE, excess_pct DOUBLE, excess_pct_smoothed DOUBLE,
    co2_t DOUBLE, anomaly_score DOUBLE, is_anomaly BOOLEAN
);
CREATE TABLE IF NOT EXISTS events (
    event_id INTEGER, date DATE, type VARCHAR, source VARCHAR
);
CREATE TABLE IF NOT EXISTS messages (
    message_id INTEGER PRIMARY KEY, received_at TIMESTAMP, raw_text VARCHAR, style_hint VARCHAR,
    parse_status VARCHAR, report_id INTEGER
);
CREATE TABLE IF NOT EXISTS extractions (
    message_id INTEGER, field VARCHAR, value VARCHAR, uncertain BOOLEAN,
    source_span_start INTEGER, source_span_end INTEGER, corrected_value VARCHAR
);
CREATE TABLE IF NOT EXISTS remark_labels (
    report_id INTEGER, labels VARCHAR, affected_hours DOUBLE, reason VARCHAR
);
CREATE TABLE IF NOT EXISTS llm_cache (
    hash VARCHAR PRIMARY KEY, job VARCHAR, prompt_version VARCHAR, model VARCHAR,
    output_json VARCHAR, created_at TIMESTAMP
);
CREATE TABLE IF NOT EXISTS doc_chunks (
    chunk_id INTEGER, doc_name VARCHAR, section VARCHAR, text VARCHAR, embedding DOUBLE[]
);
CREATE TABLE IF NOT EXISTS eval_runs (
    run_id VARCHAR, timestamp TIMESTAMP, job VARCHAR, model VARCHAR, prompt_version VARCHAR,
    scores_json VARCHAR
);
CREATE TABLE IF NOT EXISTS analysis_meta (key VARCHAR PRIMARY KEY, value_json VARCHAR);
CREATE TABLE IF NOT EXISTS gt_errors (report_id INTEGER, error_id VARCHAR, detail VARCHAR);
CREATE TABLE IF NOT EXISTS gt_remarks (report_id INTEGER, labels VARCHAR, affected_hours DOUBLE);
"""

# Tables that hold the current dataset (cleared on reset). Caches and eval history survive.
DATASET_TABLES = [
    "noon_reports",
    "voyages",
    "findings",
    "analysis_daily",
    "events",
    "messages",
    "extractions",
    "remark_labels",
    "gt_errors",
    "gt_remarks",
    "analysis_meta",
]

_conn: duckdb.DuckDBPyConnection | None = None


def connect() -> duckdb.DuckDBPyConnection:
    global _conn
    if _conn is None:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        _conn = duckdb.connect(str(DB_PATH))
        _conn.execute(SCHEMA)
    return _conn


@contextmanager
def cursor() -> Iterator[duckdb.DuckDBPyConnection]:
    """Thread-safe cursor on the shared connection."""
    with _lock:
        cur = connect().cursor()
        try:
            yield cur
        finally:
            cur.close()


def close() -> None:
    global _conn
    if _conn is not None:
        _conn.close()
        _conn = None
