"""Clean a ship's AIS positions, resample to one row per hour, and split the track into passages (D23).

The thresholds below are processing choices, not maritime standards; they are recorded in docs/DECISIONS.md.
Every hour in a ship's time range gets a row, so missing data shows up as explicit gap hours.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from app.realdata import ais

MAX_FIX_GAP_MIN = 30.0  # an hour is "complete" only if no gap between reports exceeds this
SPIKE_MIN_KN = 40.0  # a fix is a spike if reaching it and leaving it both imply more than this...
SPIKE_SOG_FACTOR = 2.0  # ...and more than this multiple of the reported speed
SPIKE_MIN_NM = 0.5  # ignore tiny jumps
STATIONARY_SOG_KN = 1.0  # median hourly SOG below this counts as stopped
STEAMING_SOG_KN = 5.0  # median hourly SOG at or above this counts as steaming
PORT_STAY_MIN_HOURS = 3  # this many stopped hours in a row split passages (port or anchorage)
COVERAGE_GAP_MIN_HOURS = 6  # this many hours with no data in a row split passages (out of AIS coverage)
MIN_PASSAGE_STEAMING_HOURS = 6  # shorter passages are dropped

EARTH_RADIUS_NM = 3440.065


def haversine_nm(lat1: np.ndarray, lon1: np.ndarray, lat2: np.ndarray, lon2: np.ndarray) -> np.ndarray:
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(lon2 - lon1)
    a = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return np.asarray(2 * EARTH_RADIUS_NM * np.arcsin(np.sqrt(a)))


def load_positions(mmsis: list[int], root: Path | None = None) -> pd.DataFrame:
    glob = ((root or ais.REAL_DIR) / "positions" / "*.parquet").as_posix()
    ids = ",".join(str(int(m)) for m in mmsis) or "NULL"
    con = duckdb.connect()
    try:
        con.execute("SET enable_progress_bar = false")
        return con.execute(f"SELECT * FROM read_parquet('{glob}') WHERE mmsi IN ({ids}) ORDER BY mmsi, ts").df()
    finally:
        con.close()


def remove_spikes(pos: pd.DataFrame) -> pd.DataFrame:
    """Drop isolated position spikes: fixes that are impossible to reach and impossible to leave."""
    p = pos.dropna(subset=["lat", "lon"]).sort_values("ts").reset_index(drop=True)
    if len(p) < 3:
        return p
    lat, lon = p["lat"].to_numpy(), p["lon"].to_numpy()
    hours = p["ts"].diff().dt.total_seconds().to_numpy() / 3600
    d = np.r_[np.nan, haversine_nm(lat[:-1], lon[:-1], lat[1:], lon[1:])]
    with np.errstate(divide="ignore", invalid="ignore"):
        implied_in = np.where(hours > 0, d / hours, np.inf)
    implied_out = np.r_[implied_in[1:], np.nan]
    d_out = np.r_[d[1:], np.nan]
    limit = np.maximum(SPIKE_MIN_KN, SPIKE_SOG_FACTOR * p["sog"].fillna(0).to_numpy())
    spike = (implied_in > limit) & (implied_out > limit) & (d > SPIKE_MIN_NM) & (d_out > SPIKE_MIN_NM)
    return p[~spike].reset_index(drop=True)


def to_hourly(pos: pd.DataFrame) -> pd.DataFrame:
    """One ship's positions to one row per UTC hour, including empty hours as gaps."""
    draught = pos.dropna(subset=["draught"]).sort_values("ts")[["ts", "draught"]]
    p = remove_spikes(pos)
    cols = ["hour", "n_reports", "lat", "lon", "sog_median_kn", "sog_mean_kn", "track_nm", "max_gap_min"]
    if p.empty:
        return pd.DataFrame(columns=cols)
    p = p.assign(hour=p["ts"].dt.floor("h"))
    gap_min = p["ts"].diff().dt.total_seconds().div(60)
    step_nm = np.r_[
        0.0,
        haversine_nm(
            p["lat"].to_numpy()[:-1], p["lon"].to_numpy()[:-1], p["lat"].to_numpy()[1:], p["lon"].to_numpy()[1:]
        ),
    ]
    # distance leading into each fix counts towards the fix's hour (unless it crosses a long gap); for
    # completeness only gaps inside the hour count, plus the lead and tail added below
    same_hour = p["hour"].eq(p["hour"].shift())
    p = p.assign(
        gap_min=gap_min.where(same_hour),
        step_nm=np.where(gap_min.fillna(0) <= MAX_FIX_GAP_MIN, step_nm, 0.0),
    )
    g = p.groupby("hour")
    h = pd.DataFrame(
        {
            "n_reports": g.size(),
            "lat": g["lat"].mean(),
            "lon": g["lon"].mean(),
            "sog_median_kn": g["sog"].median(),
            "sog_mean_kn": g["sog"].mean(),
            "track_nm": g["step_nm"].sum(),
            "first_ts": g["ts"].min(),
            "last_ts": g["ts"].max(),
            "max_gap_min": g["gap_min"].max(),
            "nav_status": g["nav_status"].agg(lambda s: s.mode().iat[0] if s.notna().any() else None),
        }
    )
    full = pd.date_range(h.index.min(), h.index.max(), freq="h", name="hour")
    h = h.reindex(full)
    h["n_reports"] = h["n_reports"].fillna(0).astype(int)
    # gap at the start and end of each hour too, so a lone report does not make an hour look complete
    lead = (h["first_ts"] - h.index).dt.total_seconds().div(60)
    tail = (h.index + pd.Timedelta(hours=1) - h["last_ts"]).dt.total_seconds().div(60)
    h["max_gap_min"] = pd.concat([h["max_gap_min"], lead, tail], axis=1).max(axis=1).fillna(60.0)
    h["complete"] = (h["n_reports"] > 0) & (h["max_gap_min"] <= MAX_FIX_GAP_MIN)
    h = h.drop(columns=["first_ts", "last_ts"]).reset_index()
    if not draught.empty:
        d = draught.assign(hour=draught["ts"].dt.floor("h")).groupby("hour")["draught"].last()
        h["draught_m"] = h["hour"].map(d).ffill()
    else:
        h["draught_m"] = np.nan
    state = np.where(
        h["n_reports"] == 0,
        "no_data",
        np.where(
            h["sog_median_kn"] < STATIONARY_SOG_KN,
            "stopped",
            np.where(h["sog_median_kn"] >= STEAMING_SOG_KN, "steaming", "slow"),
        ),
    )
    h["state"] = state
    return h


def _runs(mask: pd.Series) -> pd.Series:
    """Length of the run of True values each row belongs to (0 for False rows)."""
    grp = (mask != mask.shift()).cumsum()
    size = mask.groupby(grp).transform("size")
    return size.where(mask, 0)


def split_passages(h: pd.DataFrame) -> pd.DataFrame:
    """Label each hour with a passage number; separators are long stops and long coverage gaps."""
    if h.empty:
        return h.assign(passage=pd.Series(dtype="Int64"))
    stop_run = _runs(h["state"] == "stopped")
    gap_run = _runs(h["state"] == "no_data")
    separator = (stop_run >= PORT_STAY_MIN_HOURS) | (gap_run >= COVERAGE_GAP_MIN_HOURS)
    block = (separator != separator.shift()).cumsum()
    passage = block.where(~separator)
    steaming = (h["state"] == "steaming").groupby(passage).transform("sum")
    passage = passage.where(steaming >= MIN_PASSAGE_STEAMING_HOURS)
    codes = {b: i + 1 for i, b in enumerate(sorted(passage.dropna().unique()))}
    return h.assign(passage=passage.map(codes).astype("Int64"))


def longest_run_hours(h: pd.DataFrame) -> int:
    """Longest run of complete steaming hours (what a 24-hour good-weather rule can at most use)."""
    ok = h["complete"] & (h["state"] == "steaming")
    return int(_runs(ok).max()) if len(h) else 0


def summarise_passages(h: pd.DataFrame) -> pd.DataFrame:
    p = h.dropna(subset=["passage"])
    if p.empty:
        return pd.DataFrame()
    g = p.groupby("passage")
    return pd.DataFrame(
        {
            "start": g["hour"].min(),
            "end": g["hour"].max() + pd.Timedelta(hours=1),
            "hours": g.size(),
            "steaming_hours": g["state"].agg(lambda s: int((s == "steaming").sum())),
            "gap_hours": g["complete"].agg(lambda s: int((~s).sum())),
            "track_nm": g["track_nm"].sum().round(1),
            "sog_median_kn": g["sog_median_kn"].median().round(2),
            "draught_start_m": g["draught_m"].first(),
            "draught_end_m": g["draught_m"].last(),
            "longest_steaming_run_h": g.apply(longest_run_hours, include_groups=False),
        }
    ).reset_index()
