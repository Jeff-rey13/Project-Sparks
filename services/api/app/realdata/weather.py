"""Hourly weather along the chosen ships' tracks, from Open-Meteo (D21, D26).

For every steaming hour the ship's mean position is snapped to a 0.05° cell, and three requests per day
fetch the weather for the cells visited that day:

- wind: ERA5 (0.25°), with ECMWF IFS (9 km) as a second opinion;
- waves: DWD EWAM (0.05°, Europe), which resolves the Kattegat and the Belts;
- waves and currents: Météo-France MFWAM waves (0.08°) as a second opinion, and SMOC currents (0.08°).

Responses are cached in `real.duckdb`, so a rerun only asks for cells it has not seen. The wave and current
services return the nearest sea grid point, however far away it is, so an hour is marked coastal when that
point is far from the ship. A missing wave value means the ship is in a canal, river or inner fjord.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import duckdb
import httpx
import numpy as np
import pandas as pd

from app.llm.rag import warranty
from app.realdata import hourly, store

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
MARINE_URL = "https://marine-api.open-meteo.com/v1/marine"

CELL_DEG = 0.05  # requests are made per 0.05° cell, the grid of the finest model used (EWAM)
LOCATIONS_PER_REQUEST = 100
CALLS_PER_MINUTE = 300  # half the free tier's 600 a minute; each location in a request counts as one call
KMH_PER_KN = 1.852
COASTAL_KM = 10.0  # wave grid point further than this from the ship: the hour is treated as coastal

# Beaufort force by wind speed in whole knots, upper limit of each force (Met Office Beaufort wind force
# scale: force 0 below 1 kn, 1: 1-3, 2: 4-6, 3: 7-10, 4: 11-16, 5: 17-21, 6: 22-27, 7: 28-33, 8: 34-40,
# 9: 41-47, 10: 48-55, 11: 56-63, 12: 64 and over).
BEAUFORT_UPPER_KN = (0, 3, 6, 10, 16, 21, 27, 33, 40, 47, 55, 63)

# Clause 29.1 of the sample charter party (docs/knowledge/charter_party_performance_clause.md).
GOOD_WEATHER_MAX_BF = int(warranty()["good_weather_max_beaufort"])
GOOD_WEATHER_MAX_HS_M = float(warranty()["good_weather_max_wave_height_m"])

# Each source: request parameters and how response keys map to cache columns. The grid point the service
# used is stored as <prefix>_grid_lat / <prefix>_grid_lon.
SOURCES: dict[str, dict[str, Any]] = {
    "wind": {
        "url": ARCHIVE_URL,
        "params": {
            "hourly": "wind_speed_10m,wind_direction_10m",
            "models": "era5,ecmwf_ifs",
            "wind_speed_unit": "kn",
            "cell_selection": "sea",
        },
        "columns": {
            "wind_speed_10m_era5": "wind_kn",
            "wind_direction_10m_era5": "wind_dir_deg",
            "wind_speed_10m_ecmwf_ifs": "wind_ifs_kn",
        },
    },
    "wave_fine": {
        "url": MARINE_URL,
        "params": {"hourly": "wave_height", "models": "ewam", "cell_selection": "sea"},
        "columns": {"wave_height": "hs_ewam_m"},
    },
    "wave_current": {
        "url": MARINE_URL,
        "params": {
            "hourly": "wave_height,ocean_current_velocity,ocean_current_direction",
            "models": "meteofrance_wave,meteofrance_currents",
            "cell_selection": "sea",
        },
        "columns": {
            "wave_height_meteofrance_wave": "hs_mfwam_m",
            "ocean_current_velocity_meteofrance_currents": "current_kmh",
            "ocean_current_direction_meteofrance_currents": "current_dir_deg",
        },
    },
}

Getter = Callable[[str, dict[str, Any]], Any]


def _http_get(url: str, params: dict[str, Any]) -> Any:
    r = httpx.get(url, params=params, timeout=httpx.Timeout(60, read=120))
    r.raise_for_status()
    return r.json()


def beaufort(wind_kn: Iterable[float] | pd.Series) -> np.ndarray:
    """Beaufort force from wind speed in knots. Speeds are rounded to the nearest whole knot first (half up),
    as an observer would report them, because the scale is published in whole knots."""
    kn = np.floor(np.asarray(wind_kn, dtype=float) + 0.5)
    bf = np.searchsorted(np.asarray(BEAUFORT_UPPER_KN, dtype=float), kn, side="left").astype(float)
    bf[np.isnan(kn)] = np.nan
    return np.asarray(bf)


def cells(ships: list[str], root: Path | None = None) -> pd.DataFrame:
    """Distinct (day, cell) pairs visited by the ships while under way."""
    con = duckdb.connect(str(store.db_path(root)), read_only=True)
    try:
        d = con.execute(
            f"""
            SELECT DISTINCT CAST(hour AS DATE) AS day,
                CAST(round(lat / {CELL_DEG}) AS INTEGER) AS cell_i,
                CAST(round(lon / {CELL_DEG}) AS INTEGER) AS cell_j
            FROM ais_hourly
            WHERE ship IN (SELECT unnest(?)) AND lat IS NOT NULL AND state IN ('steaming', 'slow')
            ORDER BY 1, 2, 3
            """,
            [ships],
        ).df()
    finally:
        con.close()
    return d.assign(day=pd.to_datetime(d["day"]).dt.date)


def parse(source: str, payload: Any, locs: pd.DataFrame) -> pd.DataFrame:
    """Turn one response (a list with one entry per requested location) into cache rows."""
    spec = SOURCES[source]
    items = payload if isinstance(payload, list) else [payload]
    if len(items) != len(locs):
        raise ValueError(f"{source}: asked for {len(locs)} locations, got {len(items)}")
    frames = []
    for (_, loc), item in zip(locs.iterrows(), items, strict=True):
        h = item["hourly"]
        f = pd.DataFrame({"time": pd.to_datetime(h["time"])})
        for key, col in spec["columns"].items():
            f[col] = pd.to_numeric(pd.Series(h.get(key, [None] * len(f))), errors="coerce")
        frames.append(
            f.assign(
                cell_i=int(loc["cell_i"]),
                cell_j=int(loc["cell_j"]),
                **{f"{source}_grid_lat": float(item["latitude"]), f"{source}_grid_lon": float(item["longitude"])},
            )
        )
    return pd.concat(frames, ignore_index=True)


class _Throttle:
    """Keeps the call count under CALLS_PER_MINUTE over a sliding minute."""

    def __init__(self, per_minute: int, sleep: Callable[[float], None] = time.sleep) -> None:
        self.per_minute, self.sleep, self.log = per_minute, sleep, []  # type: ignore[var-annotated]

    def wait(self, calls: int) -> None:
        while True:
            now = time.monotonic()
            self.log = [(t, n) for t, n in self.log if now - t < 60]
            if sum(n for _, n in self.log) + calls <= self.per_minute:
                self.log.append((now, calls))
                return
            self.sleep(max(0.5, 60 - (now - self.log[0][0])))


def _cached(con: duckdb.DuckDBPyConnection, source: str) -> set[tuple[Any, int, int]]:
    table = f"wx_{source}"
    if not con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [table]).fetchone()[0]:  # type: ignore[index]
        return set()
    rows = con.execute(f"SELECT DISTINCT CAST(time AS DATE), cell_i, cell_j FROM {table}").fetchall()
    return {(d, i, j) for d, i, j in rows}


def fetch(
    ships: list[str],
    root: Path | None = None,
    get: Getter = _http_get,
    throttle: _Throttle | None = None,
    progress: Callable[[str], None] = print,
) -> dict[str, int]:
    """Fetch and cache the weather for every (day, cell) the ships visited. Returns new rows per source."""
    need = cells(ships, root)
    thr = throttle or _Throttle(CALLS_PER_MINUTE)
    con = duckdb.connect(str(store.db_path(root)))
    added: dict[str, int] = {}
    try:
        for source, spec in SOURCES.items():
            have = _cached(con, source)
            todo = need[[(d, i, j) not in have for d, i, j in need.itertuples(index=False)]]
            added[source] = 0
            for day, group in todo.groupby("day"):
                for start in range(0, len(group), LOCATIONS_PER_REQUEST):
                    locs = group.iloc[start : start + LOCATIONS_PER_REQUEST]
                    params = {
                        **spec["params"],
                        "latitude": ",".join(f"{i * CELL_DEG:.2f}" for i in locs["cell_i"]),
                        "longitude": ",".join(f"{j * CELL_DEG:.2f}" for j in locs["cell_j"]),
                        "start_date": day.isoformat(),
                        "end_date": day.isoformat(),
                        "timezone": "GMT",
                    }
                    thr.wait(len(locs))
                    rows = parse(source, get(spec["url"], params), locs)  # noqa: F841  (read by DuckDB)
                    con.execute(f"CREATE TABLE IF NOT EXISTS wx_{source} AS SELECT * FROM rows LIMIT 0")
                    con.execute(f"INSERT INTO wx_{source} BY NAME SELECT * FROM rows")
                    added[source] += len(rows)
                progress(f"{source}: {day} done ({len(group)} cells)")
    finally:
        con.close()
    return added


def _bearing_deg(lat1: Any, lon1: Any, lat2: Any, lon2: Any) -> np.ndarray:
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dl = np.radians(np.asarray(lon2, dtype=float) - np.asarray(lon1, dtype=float))
    x = np.sin(dl) * np.cos(p2)
    y = np.cos(p1) * np.sin(p2) - np.sin(p1) * np.cos(p2) * np.cos(dl)
    return np.asarray((np.degrees(np.arctan2(x, y)) + 360) % 360)


def course_over_ground(h: pd.DataFrame) -> pd.Series:
    """Track direction for each hour, from the previous to the next hourly position of the same ship (or the
    nearest available neighbour at the ends of a run)."""
    out = pd.Series(np.nan, index=h.index)
    for _, g in h.sort_values("hour").groupby("ship"):
        g = g.set_index("hour")
        full = g.reindex(pd.date_range(g.index.min(), g.index.max(), freq="h"))
        prev_lat = full["lat"].shift(1).fillna(full["lat"])
        prev_lon = full["lon"].shift(1).fillna(full["lon"])
        next_lat = full["lat"].shift(-1).fillna(full["lat"])
        next_lon = full["lon"].shift(-1).fillna(full["lon"])
        cog = pd.Series(_bearing_deg(prev_lat, prev_lon, next_lat, next_lon), index=full.index)
        moved = hourly.haversine_nm(prev_lat.to_numpy(), prev_lon.to_numpy(), next_lat.to_numpy(), next_lon.to_numpy())
        cog[(moved < 0.1) | np.isnan(moved)] = np.nan
        out.loc[g["_row"].to_numpy()] = cog.reindex(g.index).to_numpy()
    return out


def _at_midpoint(w: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    """Hourly AIS rows cover [hour, hour+1); model values are instants. Use the mean of the values at the
    start and the end of the hour when both are cached, else the value at the start."""
    w = w.sort_values(["cell_i", "cell_j", "time"])
    nxt = w.groupby(["cell_i", "cell_j"])[cols].shift(-1)
    same_next = w.groupby(["cell_i", "cell_j"])["time"].shift(-1) == w["time"] + pd.Timedelta(hours=1)
    for c in cols:
        w[c] = np.where(same_next & nxt[c].notna() & w[c].notna(), (w[c] + nxt[c]) / 2, w[c])
    return w


def build(ships: list[str], root: Path | None = None) -> dict[str, dict[str, int]]:
    """Join the cached weather to each ship hour and write the `ship_weather` table."""
    con = duckdb.connect(str(store.db_path(root)))
    try:
        h = con.execute(
            "SELECT ship, hour, lat, lon, sog_median_kn, state, complete, passage, draught_m "
            "FROM ais_hourly WHERE ship IN (SELECT unnest(?))",
            [ships],
        ).df()
        wx = {s: con.execute(f"SELECT * FROM wx_{s}").df() for s in SOURCES}
    finally:
        con.close()
    h["_row"] = np.arange(len(h))
    h["cog_deg"] = course_over_ground(h)
    h["cell_i"] = np.round(h["lat"] / CELL_DEG).astype("Int64")
    h["cell_j"] = np.round(h["lon"] / CELL_DEG).astype("Int64")
    out = h
    for s, w in wx.items():
        speeds = [c for c in SOURCES[s]["columns"].values() if not c.endswith("_deg")]
        w = _at_midpoint(w.copy(), speeds).drop_duplicates(["cell_i", "cell_j", "time"])
        w = w.astype({"cell_i": "Int64", "cell_j": "Int64"})
        out = out.merge(w, how="left", left_on=["cell_i", "cell_j", "hour"], right_on=["cell_i", "cell_j", "time"])
        out = out.drop(columns="time")
    under_way = out["state"].isin(["steaming", "slow"]) & out["lat"].notna()
    out = out.sort_values("_row").reset_index(drop=True)

    def grid_km(prefix: str) -> np.ndarray:
        return np.asarray(
            hourly.haversine_nm(
                out["lat"].to_numpy(float),
                out["lon"].to_numpy(float),
                out[f"{prefix}_grid_lat"].to_numpy(float),
                out[f"{prefix}_grid_lon"].to_numpy(float),
            )
            * KMH_PER_KN
        )

    out["ewam_grid_km"] = grid_km("wave_fine")
    out["mfwam_grid_km"] = grid_km("wave_current")
    out["current_kn"] = out["current_kmh"] / KMH_PER_KN
    # Current direction is where the current flows to; its component along the ship's track adds to speed
    # over ground, so speed through the water is speed over ground minus that component.
    rel = np.radians(out["current_dir_deg"] - out["cog_deg"])
    out["current_along_kn"] = out["current_kn"] * np.cos(rel)
    out["stw_est_kn"] = out["sog_median_kn"] - out["current_along_kn"]
    out["bf"] = beaufort(out["wind_kn"])
    out["bf_ifs"] = beaufort(out["wind_ifs_kn"])
    out["coastal"] = (out["ewam_grid_km"] > COASTAL_KM) | out["ewam_grid_km"].isna()
    # No wave value at a nearby grid point: the ship is in a canal, river or inner fjord (e.g. the Kiel Canal).
    # The sea state is unknown there, which is different from bad weather.
    out["no_sea_data"] = out["hs_ewam_m"].isna()
    out["wind_ok"] = out["bf"] <= GOOD_WEATHER_MAX_BF
    out["wave_ok"] = out["hs_ewam_m"] <= GOOD_WEATHER_MAX_HS_M
    out["good_weather"] = under_way & out["wind_ok"] & out["wave_ok"] & ~out["coastal"]
    second = (out["bf_ifs"] <= GOOD_WEATHER_MAX_BF) & (out["hs_mfwam_m"] <= GOOD_WEATHER_MAX_HS_M)
    out["sources_agree"] = (out["wind_ok"] & out["wave_ok"]) == second
    cols = [
        "ship", "hour", "passage", "state", "complete", "lat", "lon", "sog_median_kn", "cog_deg", "draught_m",
        "wind_kn", "wind_ifs_kn", "wind_dir_deg", "bf", "bf_ifs", "hs_ewam_m", "hs_mfwam_m",
        "current_kn", "current_dir_deg", "current_along_kn", "stw_est_kn",
        "ewam_grid_km", "mfwam_grid_km", "coastal", "no_sea_data", "wind_ok", "wave_ok", "good_weather", "sources_agree",
    ]  # fmt: skip
    sw = out.loc[:, cols]  # noqa: F841  (read by DuckDB below)
    con = duckdb.connect(str(store.db_path(root)))
    try:
        existing = [
            r[0]
            for r in con.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name = 'ship_weather' ORDER BY ordinal_position"
            ).fetchall()
        ]
        if existing and existing != cols:  # derived table: rebuild it when its columns change
            con.execute("DROP TABLE ship_weather")
        con.execute("CREATE TABLE IF NOT EXISTS ship_weather AS SELECT * FROM sw LIMIT 0")
        con.execute("DELETE FROM ship_weather WHERE ship IN (SELECT DISTINCT ship FROM sw)")
        con.execute("INSERT INTO ship_weather BY NAME SELECT * FROM sw")
    finally:
        con.close()
    summary = {}
    for ship, g in out[under_way].groupby("ship"):
        summary[str(ship)] = {
            "hours_under_way": len(g),
            "with_weather": int(g["wind_kn"].notna().sum()),
            "coastal": int(g["coastal"].sum()),
            "no_sea_data": int(g["no_sea_data"].sum()),
            "good_weather": int(g["good_weather"].sum()),
            "sources_disagree": int((~g["sources_agree"]).sum()),
        }
    return summary


def time_offset_check(ships: list[str], root: Path | None = None, lags: range = range(-3, 4)) -> pd.DataFrame:
    """Check that AIS timestamps are UTC (D21). A ship holding steady power gains speed over ground when the
    current runs with it, so hour-to-hour changes in speed over ground should follow the modelled current
    along the track most closely at lag 0. If AIS times were Danish summer time (UTC+2) the best match would
    sit at lag -2."""
    con = duckdb.connect(str(store.db_path(root)), read_only=True)
    try:
        d = con.execute(
            "SELECT ship, passage, hour, sog_median_kn, current_along_kn FROM ship_weather "
            "WHERE ship IN (SELECT unnest(?)) AND state = 'steaming' AND NOT coastal ORDER BY ship, hour",
            [ships],
        ).df()
    finally:
        con.close()
    rows = []
    for lag in lags:
        parts = []
        for _, g in d.groupby(["ship", "passage"]):
            g = g.set_index("hour").asfreq("h")
            sog = g["sog_median_kn"] - g["sog_median_kn"].rolling(13, center=True, min_periods=7).median()
            cur = g["current_along_kn"].shift(-lag)
            cur = cur - cur.rolling(13, center=True, min_periods=7).median()
            parts.append(pd.DataFrame({"sog": sog, "cur": cur}).dropna())
        both = pd.concat(parts) if parts else pd.DataFrame(columns=["sog", "cur"])
        r = float(both["sog"].corr(both["cur"])) if len(both) > 2 else math.nan
        rows.append({"lag_h": lag, "hours": len(both), "correlation": round(r, 3)})
    return pd.DataFrame(rows)
