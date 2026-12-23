"""Load days from the Danish Maritime Authority's historical AIS archive (http://aisdata.ais.dk, D21).

One day is a ~0.6 GB zip holding a ~3.7 GB CSV. Each day is downloaded, unzipped, cut down to cargo ships of
at least MIN_LENGTH_M (D24) and written as two small Parquet files; the raw files are then deleted.

- `static/<day>.parquet`: one row per ship per day (identity, size, draught range, destinations).
- `positions/<day>.parquet`: that ship's position reports, deduplicated, with impossible values removed.

Most AIS rows carry no ship type or length (those come from separate static messages), so the ship's identity
is resolved per day first and its positions are kept by MMSI.
"""

from __future__ import annotations

import zipfile
from datetime import date, timedelta
from pathlib import Path

import duckdb
import httpx

from app import db

BASE_URL = "http://aisdata.ais.dk"
REAL_DIR = db.DATA_DIR / "real"
MIN_LENGTH_M = 100.0  # keep cargo ships of at least this length; the shortlist narrows further (D24)
SHIP_TYPE = "Cargo"
SOG_NOT_AVAILABLE = 102.3  # AIS value meaning "speed not available"
VALID_ROW = "type_of_mobile = 'Class A' AND data_source_type = 'AIS'"


def day_name(d: date) -> str:
    return f"aisdk-{d.isoformat()}"


def days(start: date, end: date) -> list[date]:
    return [start + timedelta(n) for n in range((end - start).days + 1)]


def paths(d: date, root: Path | None = None) -> dict[str, Path]:
    r = root or REAL_DIR
    n = day_name(d)
    return {
        "zip": r / "raw" / f"{n}.zip",
        "csv": r / "raw" / f"{n}.csv",
        "static": r / "static" / f"{d.isoformat()}.parquet",
        "positions": r / "positions" / f"{d.isoformat()}.parquet",
    }


def download_day(d: date, root: Path | None = None) -> Path:
    """Download one day's zip (skipped if already there). Writes to a .part file first."""
    p = paths(d, root)["zip"]
    if p.exists():
        return p
    p.parent.mkdir(parents=True, exist_ok=True)
    part = p.with_suffix(".zip.part")
    with httpx.stream("GET", f"{BASE_URL}/{p.name}", timeout=httpx.Timeout(60, read=300)) as r:
        r.raise_for_status()
        with part.open("wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
    part.replace(p)
    return p


def _source(csv: Path) -> str:
    # The quote character is set explicitly: auto-detection can miss it when the sampled rows hold no quotes,
    # and destinations such as "PORT SAID,EGYPT" then split into an extra column. A line that is still broken
    # is either rejected by the reader or read shifted by one column; a shifted line loses the "AIS" value in
    # its data source column, so only rows with that value are used (VALID_ROW) and the rest are counted.
    return (
        f"read_csv('{csv.as_posix()}', header=true, all_varchar=true, normalize_names=true, "
        "delim=',', quote='\"', escape='\"', ignore_errors=true, store_rejects=true)"
    )


STATIC_SQL = """
SELECT
    try_cast(mmsi AS BIGINT) AS mmsi,
    DATE '{day}' AS day,
    mode(imo) FILTER (WHERE imo NOT IN ('Unknown', '')) AS imo,
    mode(_name) FILTER (WHERE _name <> '') AS name,
    mode(callsign) FILTER (WHERE callsign NOT IN ('Unknown', '')) AS callsign,
    mode(ship_type) FILTER (WHERE ship_type NOT IN ('Undefined', '')) AS ship_type,
    mode(cargo_type) FILTER (WHERE cargo_type <> '') AS cargo_type,
    max(try_cast(length AS DOUBLE)) AS length_m,
    max(try_cast(width AS DOUBLE)) AS width_m,
    min(try_cast(draught AS DOUBLE)) AS draught_min_m,
    max(try_cast(draught AS DOUBLE)) AS draught_max_m,
    list_distinct(list(destination) FILTER (WHERE destination NOT IN ('Unknown', ''))) AS destinations,
    count(*) AS n_rows
FROM {src}
WHERE {valid}
GROUP BY 1
HAVING ship_type = '{ship_type}' AND length_m >= {min_length}
"""

# Rows with a valid position, plus rows that only report a draught (static messages), for the kept ships.
POSITIONS_SQL = """
WITH p AS (
    SELECT
        strptime(timestamp, '%d/%m/%Y %H:%M:%S') AS ts,
        try_cast(mmsi AS BIGINT) AS mmsi,
        try_cast(latitude AS DOUBLE) AS lat,
        try_cast(longitude AS DOUBLE) AS lon,
        nullif(navigational_status, 'Unknown value') AS nav_status,
        try_cast(sog AS DOUBLE) AS sog,
        try_cast(cog AS DOUBLE) AS cog,
        try_cast(heading AS DOUBLE) AS heading,
        try_cast(draught AS DOUBLE) AS draught
    FROM {src}
    WHERE {valid}
), clean AS (
    SELECT
        ts, mmsi,
        CASE WHEN lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180 THEN lat END AS lat,
        CASE WHEN lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180 THEN lon END AS lon,
        nav_status,
        CASE WHEN sog >= 0 AND sog < {sog_na} THEN sog END AS sog,
        CASE WHEN cog >= 0 AND cog < 360 THEN cog END AS cog,
        CASE WHEN heading >= 0 AND heading < 360 THEN heading END AS heading,
        CASE WHEN draught > 0 THEN draught END AS draught
    FROM p
    WHERE mmsi IN (SELECT mmsi FROM static_day)
)
SELECT DISTINCT ON (mmsi, ts, lat, lon) *
FROM clean
WHERE lat IS NOT NULL OR draught IS NOT NULL
ORDER BY mmsi, ts
"""


def extract_day(d: date, root: Path | None = None, keep_raw: bool = False) -> dict[str, int]:
    """Unzip one downloaded day, write its static and positions Parquet files, then delete the raw files."""
    p = paths(d, root)
    with zipfile.ZipFile(p["zip"]) as z:
        member = next(i for i in z.infolist() if i.filename.endswith(".csv"))
        member.filename = p["csv"].name
        z.extract(member, p["csv"].parent)
    p["static"].parent.mkdir(parents=True, exist_ok=True)
    p["positions"].parent.mkdir(parents=True, exist_ok=True)
    src = _source(p["csv"])
    con = duckdb.connect()
    try:
        con.execute("SET enable_progress_bar = false")
        con.execute(
            "CREATE TEMP TABLE static_day AS "
            + STATIC_SQL.format(
                day=d.isoformat(), src=src, valid=VALID_ROW, ship_type=SHIP_TYPE, min_length=MIN_LENGTH_M
            )
        )
        shifted = con.execute(f"SELECT count(*) FROM {src} WHERE data_source_type IS DISTINCT FROM 'AIS'").fetchone()
        unreadable = con.execute("SELECT count(*) FROM reject_errors").fetchone()
        rejected = ((shifted[0] if shifted else 0) + (unreadable[0] if unreadable else 0),)
        con.execute(f"COPY static_day TO '{p['static'].as_posix()}' (FORMAT parquet, COMPRESSION zstd)")
        con.execute(
            f"COPY ({POSITIONS_SQL.format(src=src, valid=VALID_ROW, sog_na=SOG_NOT_AVAILABLE)}) "
            f"TO '{p['positions'].as_posix()}' (FORMAT parquet, COMPRESSION zstd)"
        )
        ships = con.execute("SELECT count(*) FROM static_day").fetchone()
        rows = con.execute(f"SELECT count(*) FROM read_parquet('{p['positions'].as_posix()}')").fetchone()
    finally:
        con.close()
    p["csv"].unlink(missing_ok=True)
    if not keep_raw:
        p["zip"].unlink(missing_ok=True)
    return {
        "ships": int(ships[0]) if ships else 0,
        "rows": int(rows[0]) if rows else 0,
        "rejected_rows": int(rejected[0]) if rejected else 0,
    }


def fetch(start: date, end: date, root: Path | None = None, keep_raw: bool = False) -> list[dict[str, object]]:
    """Download and extract every day in [start, end]; days already extracted are skipped."""
    out: list[dict[str, object]] = []
    for d in days(start, end):
        p = paths(d, root)
        if p["positions"].exists() and p["static"].exists():
            out.append({"day": d.isoformat(), "skipped": True})
            continue
        download_day(d, root)
        out.append({"day": d.isoformat(), **extract_day(d, root, keep_raw=keep_raw)})
        print(out[-1], flush=True)
    return out
