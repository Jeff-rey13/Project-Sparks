"""Read-only API for the real-ship analysis (D25 to D27). Ships appear only by code."""

from __future__ import annotations

import math
from typing import Any

import duckdb
import httpx
import pandas as pd
from fastapi import APIRouter, HTTPException

from app.realdata import clause, sea, store

router = APIRouter(prefix="/api/real")

ATTRIBUTION = (
    "AIS data: Danish Maritime Authority. Weather data: Open-Meteo.com (CC BY 4.0), generated using "
    "Copernicus Climate Change Service information."
)
HOW_TO = "make ais-fetch START=2026-06-01 END=2026-06-30, then ais-build, ais-weather and ais-assess (README)"
TABLES = ("hour_assessment", "gw_days", "passage_assessment")


def _clean(v: Any) -> Any:
    if v is None or (isinstance(v, float) and math.isnan(v)) or v is pd.NaT:
        return None
    if isinstance(v, pd.Timestamp):
        return v.isoformat()
    if hasattr(v, "item"):  # numpy scalars
        return _clean(v.item())
    return v


def _records(df: pd.DataFrame) -> list[dict[str, Any]]:
    return [{k: _clean(v) for k, v in r.items()} for r in df.to_dict("records")]


def _read(sql: str, params: list[Any] | None = None) -> pd.DataFrame | None:
    path = store.db_path()
    if not path.exists():
        return None
    con = duckdb.connect(str(path), read_only=True)
    try:
        have = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
        if not set(TABLES) <= have:
            return None
        return con.execute(sql, params or []).df()
    finally:
        con.close()


@router.get("/ships")
def ships() -> dict[str, Any]:
    pa = _read("SELECT * FROM passage_assessment ORDER BY ship, passage")
    if pa is None:
        return {"available": False, "how": HOW_TO, "attribution": ATTRIBUTION}
    days = _read("SELECT ship, count(*) AS n FROM gw_days GROUP BY 1")
    n_days = dict(zip(days["ship"], days["n"], strict=True)) if days is not None else {}
    out = []
    for code, g in pa.groupby("ship"):
        role, about = clause.CHOSEN.get(str(code), ("", ""))
        assessed = g[g["status"].isin(["meets_warranty", "below_warranty"])]
        out.append(
            {
                "code": code,
                "role": role,
                "about": about,
                "passages": len(g),
                "gw_days": int(n_days.get(code, 0)),
                "assessed_passages": len(assessed),
                "below_warranty": int((g["status"] == "below_warranty").sum()),
                "not_robust": int((~assessed["robust"].astype(bool)).sum()),
                "statuses": {str(k): int(v) for k, v in g["status"].value_counts().items()},
                "min_gw_speed_kn": _clean(assessed["gw_speed_kn"].min()) if len(assessed) else None,
            }
        )
    order = list(clause.CHOSEN)
    out.sort(key=lambda s: order.index(s["code"]) if s["code"] in order else len(order))
    return {
        "available": True,
        "ships": out,
        "terms": clause.terms(),
        "reasons": clause.REASON_TEXT,
        "attribution": ATTRIBUTION,
    }


@router.get("/ships/{code}")
def ship_detail(code: str) -> dict[str, Any]:
    pa = _read("SELECT * FROM passage_assessment WHERE ship = ? ORDER BY passage", [code])
    if pa is None:
        raise HTTPException(404, f"No real-ship data on this machine. {HOW_TO}")
    if pa.empty:
        raise HTTPException(404, f"Unknown ship code {code}")
    hours = _read(
        "SELECT hour, passage, lat, lon, sog_median_kn AS sog_kn, stw_est_kn AS stw_kn, bf, hs_ewam_m AS hs_m, "
        "status FROM hour_assessment WHERE ship = ? AND lat IS NOT NULL ORDER BY hour",
        [code],
    )
    days = _read("SELECT * FROM gw_days WHERE ship = ? ORDER BY start", [code])
    role, about = clause.CHOSEN.get(code, ("", ""))
    return {
        "code": code,
        "role": role,
        "about": about,
        "terms": clause.terms(),
        "passages": _records(pa),
        "gw_days": _records(days) if days is not None else [],
        "track": _records(hours) if hours is not None else [],
        "attribution": ATTRIBUTION,
    }


# ---------------------------------------------------------------- claim memo, sea conditions (D28)


@router.post("/ships/{code}/claim-memo")
def claim_memo(code: str, fresh: bool = False) -> dict[str, Any]:
    """Draft a claim memo from the Clause 29 results; the checks travel with it."""
    from app.llm.jobs import claim
    from app.llm.providers import ollama

    try:
        res = claim.memo(code, use_cache=not fresh)
    except ollama.LLMUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    if "error" in res:
        raise HTTPException(404, res["error"])
    return res


sea_router = APIRouter(prefix="/api")


def _sea(fn: Any, **kw: Any) -> dict[str, Any]:
    try:
        res: dict[str, Any] = fn(**kw)
    except (httpx.HTTPError, RuntimeError) as exc:
        raise HTTPException(502, f"The weather service did not answer: {exc}") from exc
    if "error" in res:
        raise HTTPException(400, res["error"])
    return res


@sea_router.get("/sea")
def sea_now(
    place: str | None = None, lat: float | None = None, lon: float | None = None, day: str | None = None
) -> dict[str, Any]:
    return _sea(sea.sea_conditions, place=place, lat=lat, lon=lon, day=day)


@sea_router.get("/reports/{report_id}/weather-check")
def report_weather_check(report_id: int) -> dict[str, Any]:
    from app import db

    with db.cursor() as cur:
        r = cur.execute(
            "SELECT report_date, lat, lon, beaufort, wave_height_m FROM noon_reports WHERE report_id = ?", [report_id]
        ).fetchone()
    if r is None:
        raise HTTPException(404, f"Report {report_id} not found.")
    if r[1] is None or r[2] is None:
        raise HTTPException(409, "This report has no position to check the weather at.")
    return _sea(
        sea.check_reported_weather,
        lat=float(r[1]),
        lon=float(r[2]),
        report_date=str(r[0]),
        reported_beaufort=None if r[3] is None else int(r[3]),
        reported_wave_m=None if r[4] is None else float(r[4]),
    )
