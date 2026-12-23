"""Build the real-ship tables for the chosen ships in their own DuckDB file (D22, D23).

Real-ship data lives in `<data>/real/real.duckdb`, separate from the sample database, so resetting the
sample never touches it. Ships are known by codes (SHIP-A, SHIP-B, ...). The link from code to MMSI, IMO and
name is kept only in `<data>/real/ships.json`, which stays local; the tables themselves hold no identity.
"""

from __future__ import annotations

import json
import string
from pathlib import Path

import duckdb
import pandas as pd

from app.realdata import ais, hourly


def db_path(root: Path | None = None) -> Path:
    return (root or ais.REAL_DIR) / "real.duckdb"


def ships_path(root: Path | None = None) -> Path:
    return (root or ais.REAL_DIR) / "ships.json"


def assign_codes(mmsis: list[int], root: Path | None = None) -> dict[str, int]:
    """Give each MMSI a stable code; existing codes are kept."""
    p = ships_path(root)
    codes: dict[str, int] = json.loads(p.read_text()) if p.exists() else {}
    known = set(codes.values())
    letters = iter(c for c in string.ascii_uppercase if f"SHIP-{c}" not in codes)
    for m in mmsis:
        if int(m) not in known:
            codes[f"SHIP-{next(letters)}"] = int(m)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(codes, indent=2))
    return codes


def build(mmsis: list[int], root: Path | None = None) -> dict[str, dict[str, int]]:
    """Clean, resample and split passages for the given ships, and (re)write their rows."""
    codes = assign_codes(mmsis, root)
    by_mmsi = {m: c for c, m in codes.items()}
    pos = hourly.load_positions(mmsis, root)
    hours, passages, summary = [], [], {}
    for m, p in pos.groupby("mmsi"):
        code = by_mmsi[int(m)]
        h = hourly.split_passages(hourly.to_hourly(p))
        ps = hourly.summarise_passages(h)
        hours.append(h.assign(ship=code))
        if not ps.empty:
            passages.append(ps.assign(ship=code))
        summary[code] = {
            "hours": len(h),
            "complete_hours": int(h["complete"].sum()),
            "passages": len(ps),
            "longest_steaming_run_h": hourly.longest_run_hours(h),
        }
    con = duckdb.connect(str(db_path(root)))
    try:
        if hours:
            hdf = pd.concat(hours, ignore_index=True)  # noqa: F841  (read by DuckDB below)
            con.execute("CREATE TABLE IF NOT EXISTS ais_hourly AS SELECT * FROM hdf LIMIT 0")
            con.execute("DELETE FROM ais_hourly WHERE ship IN (SELECT DISTINCT ship FROM hdf)")
            con.execute("INSERT INTO ais_hourly BY NAME SELECT * FROM hdf")
        if passages:
            pdf = pd.concat(passages, ignore_index=True)  # noqa: F841
            con.execute("CREATE TABLE IF NOT EXISTS passages AS SELECT * FROM pdf LIMIT 0")
            con.execute("DELETE FROM passages WHERE ship IN (SELECT DISTINCT ship FROM pdf)")
            con.execute("INSERT INTO passages BY NAME SELECT * FROM pdf")
    finally:
        con.close()
    return summary
