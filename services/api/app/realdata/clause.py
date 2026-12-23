"""Clause 29 speed assessment of the real ships (D27).

Reads the hourly table built in Phase 2 (`ship_weather`) and the warranty in the sample charter party, and
writes three tables to `real.duckdb`:

- `hour_assessment`: one status per ship hour; either "assessable" or the reason it is left out;
- `gw_days`: 24-hour good-weather days, cut from runs of continuous assessable hours (Clause 29.1);
- `passage_assessment`: each passage's good-weather speed against the warranted speed less the tolerance
  (Clause 29.2), the time lost if it falls short, and whether that verdict survives the second-opinion
  weather and the current-corrected speed.

Python computes every number here. The LLM jobs in Phase 4 only read these tables.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from app.llm.rag import warranty
from app.realdata import store

# Straits named in Clause 29.3, as rough latitude/longitude boxes drawn from the chart. They are not the
# official limits of any traffic separation scheme, which this project does not hold (D27).
STRAITS: dict[str, tuple[float, float, float, float]] = {  # name: (lat_min, lat_max, lon_min, lon_max)
    "Great Belt": (54.95, 55.95, 10.6, 11.2),
    "Little Belt": (55.0, 55.65, 9.45, 10.0),
    "The Sound": (55.35, 56.15, 12.45, 12.95),
    "Fehmarn Belt": (54.35, 54.75, 10.9, 11.6),
}

# A passage whose median speed over ground is this far below the warranted speed is treated as likely
# slow steaming on charterers' orders (Clause 29.3). AIS cannot show orders, so this is a processing choice
# and every such passage is reported, not silently dropped (D27).
SLOW_STEAMING_MARGIN_KN = 2.0

# Clause 29.1 asks for 24 hours of continuous steaming in good weather; Clause 29.3 excludes straits from
# the assessment. A strait or a sparse-data hour therefore does not break the 24 hours, but its speed is left
# out of the day's average. A day needs at least this many hours whose speed counts (D27).
BRIDGING = ("strait", "incomplete_data")
MIN_SPEED_HOURS_PER_DAY = 12

# All five chosen ships are container ships, which rarely sail truly empty; every passage is assessed
# against the laden warranty (D27).
LOADING = "laden"

# The ships chosen in D25, with the case each one covers. Codes only; identities stay in data/real/.
CHOSEN: dict[str, tuple[str, str]] = {
    "SHIP-A": ("Main test ship", "210 m container ship. Clean data, mostly open water, three speed levels."),
    "SHIP-K": ("Strong case", "200 m container ship. Longest runs at warranty speed, deepest draught."),
    "SHIP-C": ("Small, steady ship", "140 m container ship. Light draught, speeds close to the warranty."),
    "SHIP-D": ("Control case", "172 m container ship. Steady slow steaming: no claim should be raised."),
    "SHIP-L": ("Reserve", "169 m container ship. Sometimes takes the Kiel Canal."),
}

# Order matters: an hour gets the first reason that applies.
REASONS = (
    "not_steaming",
    "incomplete_data",
    "canal_or_river",
    "strait",
    "bad_weather",
    "coastal",
    "slow_steaming",
)

REASON_TEXT = {
    "assessable": "Good weather, steaming, complete data",
    "not_steaming": "Not steaming (stopped, manoeuvring, or no AIS data)",
    "incomplete_data": "AIS reports too sparse in this hour",
    "canal_or_river": "Canal, river or inner fjord: no sea-state data",
    "strait": "Strait (excluded by Clause 29.3)",
    "bad_weather": "Wind above Beaufort 4 or waves above 1.25 m",
    "coastal": "Too close to the coast for the wave model",
    "slow_steaming": "Passage speed suggests slow steaming on orders (Clause 29.3)",
}


def terms(
    warranted_kn: float | None = None,
    tolerance_kn: float | None = None,
    max_beaufort: float | None = None,
    max_wave_m: float | None = None,
) -> dict[str, float]:
    """Clause 29 figures from the sample charter party; any argument replaces one figure (what-if)."""
    w = warranty()
    speed = float(w[f"{LOADING}_speed_kn"]) if warranted_kn is None else float(warranted_kn)
    tol = float(w["speed_tolerance_kn"]) if tolerance_kn is None else float(tolerance_kn)
    return {
        "warranted_kn": speed,
        "tolerance_kn": tol,
        "threshold_kn": speed - tol,
        "day_hours": float(w["good_weather_min_continuous_hours"]),
        "slow_steaming_below_kn": speed - SLOW_STEAMING_MARGIN_KN,
        "max_beaufort": float(w["good_weather_max_beaufort"]) if max_beaufort is None else float(max_beaufort),
        "max_wave_m": float(w["good_weather_max_wave_height_m"]) if max_wave_m is None else float(max_wave_m),
    }


def in_strait(lat: pd.Series, lon: pd.Series) -> pd.Series:
    hit = pd.Series(False, index=lat.index)
    for la0, la1, lo0, lo1 in STRAITS.values():
        hit |= lat.between(la0, la1) & lon.between(lo0, lo1)
    return hit


def classify(
    h: pd.DataFrame,
    slow_passages: set[tuple[str, int]],
    second_opinion: bool = False,
    t: dict[str, float] | None = None,
) -> pd.Series:
    """Status of each hour. With `second_opinion`, the weather test uses ECMWF IFS wind and MFWAM waves.
    The weather limits come from `t` (see `terms`), so a what-if can move them."""
    t = t or terms()
    wind = h["bf_ifs"] if second_opinion else h["bf"]
    wave = h["hs_mfwam_m"] if second_opinion else h["hs_ewam_m"]
    wind_ok = (wind <= t["max_beaufort"]).astype("boolean").where(wind.notna(), False)
    wave_ok = (wave <= t["max_wave_m"]).astype("boolean").where(wave.notna(), False)
    slow = pd.Series(
        [(s, p) in slow_passages for s, p in zip(h["ship"], h["passage"].fillna(-1).astype(int), strict=True)],
        index=h.index,
    )
    tests = {
        "not_steaming": h["state"].ne("steaming") | h["lat"].isna(),
        "incomplete_data": ~h["complete"].fillna(False).astype(bool),
        "canal_or_river": h["no_sea_data"].fillna(False).astype(bool),
        "strait": in_strait(h["lat"], h["lon"]),
        "bad_weather": ~(wind_ok.fillna(False) & wave_ok.fillna(False)).astype(bool),
        "coastal": h["coastal"].fillna(False).astype(bool),
        "slow_steaming": slow,
    }
    status = pd.Series("assessable", index=h.index, dtype=object)
    for reason in reversed(REASONS):  # earlier reasons overwrite later ones
        status[tests[reason]] = reason
    return status


def good_weather_days(
    h: pd.DataFrame, status: pd.Series, speed_col: str, day_hours: int, strict: bool = False
) -> pd.DataFrame:
    """Non-overlapping 24-hour good-weather days, counted from the start of each run of continuous good-weather
    steaming. Hours left over at the end of a run (fewer than 24) are not used. Bridging hours (straits, sparse
    data) keep a run going but are left out of the speed; with `strict` they end it instead."""
    rows = []
    keep = ("assessable",) if strict else ("assessable", *BRIDGING)
    d = h.assign(cont=status.isin(keep), use=status.eq("assessable")).sort_values(["ship", "hour"])
    for ship, g in d.groupby("ship"):
        g = g.set_index("hour").asfreq("h")
        cont = g["cont"].fillna(False).astype(bool).to_numpy()
        same_passage = g["passage"].ne(g["passage"].shift()).cumsum().to_numpy()
        run_start = None
        for i in range(len(cont) + 1):
            if i < len(cont) and cont[i] and (run_start is None or same_passage[i] == same_passage[run_start]):
                run_start = i if run_start is None else run_start
                continue
            if run_start is not None:
                for b in range(run_start, i - day_hours + 1, day_hours):
                    blk = g.iloc[b : b + day_hours]
                    use = blk[blk["use"].fillna(False).astype(bool)]
                    if len(use) < MIN_SPEED_HOURS_PER_DAY:
                        continue
                    rows.append(
                        {
                            "ship": ship,
                            "passage": int(blk["passage"].iloc[0]),
                            "start": blk.index[0],
                            "end": blk.index[-1] + pd.Timedelta(hours=1),
                            "speed_hours": len(use),
                            "speed_kn": float(use[speed_col].mean()),
                            "sog_kn": float(use["sog_median_kn"].mean()),
                            "stw_kn": float(use["stw_est_kn"].mean()),
                            "max_bf": float(blk["bf"].max()),
                            "max_hs_m": float(blk["hs_ewam_m"].max()),
                            "mean_current_along_kn": float(use["current_along_kn"].mean()),
                            "sources_agree": bool(blk["sources_agree"].fillna(False).astype(bool).all()),
                        }
                    )
            run_start = i if i < len(cont) and cont[i] else None
    cols = [
        "ship", "passage", "start", "end", "speed_hours", "speed_kn", "sog_kn", "stw_kn", "max_bf", "max_hs_m",
        "mean_current_along_kn", "sources_agree",
    ]  # fmt: skip
    return pd.DataFrame(rows, columns=cols)


def _verdict(speed: float | None, t: dict[str, float]) -> str | None:
    if speed is None or np.isnan(speed):
        return None
    return "meets_warranty" if speed >= t["threshold_kn"] else "below_warranty"


def assess(
    h: pd.DataFrame,
    passages: pd.DataFrame,
    strict: bool = False,
    **overrides: float | None,
) -> dict[str, pd.DataFrame]:
    """Run the assessment on in-memory tables (used by `run`, the what-if tool and the tests). `overrides`
    are passed to `terms`; `strict` makes straits end a good-weather run in the main result."""
    t = terms(**overrides)
    day_h = int(t["day_hours"])
    slow = {
        (str(r.ship), int(r.passage)) for r in passages.itertuples() if r.sog_median_kn < t["slow_steaming_below_kn"]
    }
    status = classify(h, slow, t=t)
    days = good_weather_days(h, status, "sog_median_kn", day_h, strict=strict)
    days_stw = good_weather_days(h, status, "stw_est_kn", day_h, strict=strict)
    days_alt = good_weather_days(h, classify(h, slow, second_opinion=True, t=t), "sog_median_kn", day_h, strict=strict)
    days_strict = good_weather_days(h, status, "sog_median_kn", day_h, strict=True)

    def mean_speed(df: pd.DataFrame, ship: str, passage: int) -> float | None:
        s = df[(df["ship"] == ship) & (df["passage"] == passage)]["speed_kn"]
        return float(s.mean()) if len(s) else None

    rows = []
    for p in passages.itertuples():
        ship, pid = str(p.ship), int(p.passage)
        in_p = (h["ship"] == ship) & (h["passage"] == pid)
        counts = status[in_p].value_counts().to_dict()
        n_days = int(((days["ship"] == ship) & (days["passage"] == pid)).sum())
        gw = mean_speed(days, ship, pid)
        row: dict[str, Any] = {
            "ship": ship,
            "passage": pid,
            "start": p.start,
            "end": p.end,
            "distance_nm": float(p.track_nm),
            "median_sog_kn": float(p.sog_median_kn),
            "assessable_hours": int(counts.get("assessable", 0)),
            **{f"{r}_hours": int(counts.get(r, 0)) for r in REASONS},
            "gw_days": n_days,
            "gw_days_strict": int(((days_strict["ship"] == ship) & (days_strict["passage"] == pid)).sum()),
            "gw_speed_kn": gw,
            "gw_speed_stw_kn": mean_speed(days_stw, ship, pid),
            "gw_speed_second_weather_kn": mean_speed(days_alt, ship, pid),
            "warranted_kn": t["warranted_kn"],
            "threshold_kn": t["threshold_kn"],
            "time_lost_h": None,
            # the lowest warranted speed at which this passage would have fallen short (Clause 29.2 tolerance)
            "claim_if_warranty_above_kn": gw + t["tolerance_kn"] if gw is not None else None,
        }
        if (ship, pid) in slow:
            row["status"] = "not_assessable_slow_steaming"
        elif not n_days:
            row["status"] = "not_assessable_no_gw_day"
        else:
            row["status"] = _verdict(gw, t)
            if row["status"] == "below_warranty" and gw:
                row["time_lost_h"] = row["distance_nm"] / gw - row["distance_nm"] / t["threshold_kn"]
        row["verdict_stw"] = _verdict(row["gw_speed_stw_kn"], t) if n_days else None
        row["verdict_second_weather"] = _verdict(row["gw_speed_second_weather_kn"], t)
        row["robust"] = bool(
            row["status"] in ("meets_warranty", "below_warranty")
            and row["verdict_stw"] == row["status"]
            and row["verdict_second_weather"] == row["status"]
        )
        rows.append(row)
    hours = h[["ship", "hour", "passage", "lat", "lon", "sog_median_kn", "stw_est_kn", "bf", "hs_ewam_m"]].assign(
        status=status.to_numpy()
    )
    return {"hour_assessment": hours, "gw_days": days, "passage_assessment": pd.DataFrame(rows)}


def run(ships: list[str], root: Path | None = None, log: Callable[[str], None] = print) -> dict[str, Any]:
    con = duckdb.connect(str(store.db_path(root)))
    try:
        h = con.execute("SELECT * FROM ship_weather WHERE ship IN (SELECT unnest(?))", [ships]).df()
        p = con.execute("SELECT * FROM passages WHERE ship IN (SELECT unnest(?))", [ships]).df()
        out = assess(h, p)
        for name, df in out.items():
            con.register("df", df)
            con.execute(f"DROP TABLE IF EXISTS {name}")
            con.execute(f"CREATE TABLE {name} AS SELECT * FROM df")
            con.unregister("df")
    finally:
        con.close()
    pa = out["passage_assessment"]
    summary = {
        str(s): {
            "passages": len(g),
            "gw_days": int(g["gw_days"].sum()),
            **{str(k): int(v) for k, v in g["status"].value_counts().items()},
        }
        for s, g in pa.groupby("ship")
    }
    log(f"terms: {terms()}")
    return summary
