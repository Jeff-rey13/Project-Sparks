"""Rank candidate ships by how much continuous steaming the AIS archive holds for them (D24).

Clause 29.1 only counts 24 hours of continuous good-weather steaming, so a ship is only useful if its track
inside Danish AIS coverage has long unbroken steaming runs. This is a quick screen over all extracted days;
the full cleaning in `hourly.py` runs later on the ships that are chosen.

The output names real ships, so it is written to the local data folder only.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

from app.realdata import ais, hourly

SHORTLIST_MIN_LENGTH_M = 140.0  # bulk carriers and container feeders of interest (D24)
SHORTLIST_MAX_LENGTH_M = 240.0
MIN_REPORTS_PER_HOUR = 6  # quick screen: an hour with fewer reports is treated as a gap

SCREEN_SQL = """
WITH ships AS (
    SELECT mmsi,
        max(length_m) AS length_m, max(width_m) AS width_m,
        min(draught_min_m) AS draught_min_m, max(draught_max_m) AS draught_max_m,
        count(DISTINCT day) AS days_seen,
        mode(name) AS name, mode(imo) AS imo
    FROM read_parquet('{static}')
    GROUP BY 1
    HAVING length_m BETWEEN {min_len} AND {max_len}
), hrs AS (
    SELECT mmsi, date_trunc('hour', ts) AS hour, count(*) AS n, median(sog) AS sog
    FROM read_parquet('{positions}')
    WHERE lat IS NOT NULL AND mmsi IN (SELECT mmsi FROM ships)
    GROUP BY 1, 2
), steam AS (
    SELECT mmsi, hour FROM hrs WHERE n >= {min_reports} AND sog >= {steaming}
), islands AS (
    SELECT mmsi, hour,
        hour - to_hours(CAST(row_number() OVER (PARTITION BY mmsi ORDER BY hour) AS BIGINT)) AS grp
    FROM steam
), runs AS (
    SELECT mmsi, grp, count(*) AS run_h FROM islands GROUP BY 1, 2
)
SELECT s.*,
    coalesce((SELECT count(*) FROM steam t WHERE t.mmsi = s.mmsi), 0) AS steaming_hours,
    coalesce((SELECT max(run_h) FROM runs r WHERE r.mmsi = s.mmsi), 0) AS longest_run_h,
    coalesce((SELECT count(*) FROM runs r WHERE r.mmsi = s.mmsi AND run_h >= 24), 0) AS runs_24h
FROM ships s
ORDER BY runs_24h DESC, longest_run_h DESC
"""


def screen(root: Path | None = None) -> pd.DataFrame:
    r = root or ais.REAL_DIR
    sql = SCREEN_SQL.format(
        static=(r / "static" / "*.parquet").as_posix(),
        positions=(r / "positions" / "*.parquet").as_posix(),
        min_len=SHORTLIST_MIN_LENGTH_M,
        max_len=SHORTLIST_MAX_LENGTH_M,
        min_reports=MIN_REPORTS_PER_HOUR,
        steaming=hourly.STEAMING_SOG_KN,
    )
    con = duckdb.connect()
    try:
        con.execute("SET enable_progress_bar = false")
        return con.execute(sql).df()
    finally:
        con.close()


def write(df: pd.DataFrame, root: Path | None = None) -> Path:
    out = (root or ais.REAL_DIR) / "shortlist.csv"
    df.to_csv(out, index=False)
    return out
