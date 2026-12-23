"""Tool registry for L4 (investigator) and L6 (Ask Sparks).

Every tool returns small JSON computed by Python. The LLM never calculates: it
picks tools, reads their results and writes language. Arguments are validated
with Pydantic before a tool runs.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import pandas as pd
from pydantic import BaseModel, Field, ValidationError

from app import db
from app.realdata import facts, sea

OPERATIONAL = {"engine", "drifting", "slow_steaming"}


def _q(sql: str, params: list[Any] | None = None) -> pd.DataFrame:
    with db.cursor() as cur:
        df: pd.DataFrame = cur.execute(sql, params or []).df()
    return df


def _date(v: Any) -> str:
    return str(pd.Timestamp(v).date())


def _r(v: Any, nd: int = 1) -> float | None:
    if v is None or (isinstance(v, float) and v != v):
        return None
    return round(float(v), nd)


# ---------------------------------------------------------------- argument models


class NoArgs(BaseModel):
    pass


class VoyageArg(BaseModel):
    voyage_id: str = Field(pattern=r"^V\d{2}$")


class FindingsArgs(BaseModel):
    voyage_id: str | None = Field(default=None, pattern=r"^V\d{2}$")
    severity: str | None = Field(default=None, pattern=r"^(error|warning)$")
    date_from: str | None = None
    date_to: str | None = None


class RemarksArgs(BaseModel):
    voyage_id: str | None = Field(default=None, pattern=r"^V\d{2}$")
    label: str | None = Field(default=None, pattern=r"^(weather|engine|drifting|slow_steaming|passage|none)$")


class RangeArgs(BaseModel):
    date_from: str | None = None
    date_to: str | None = None


class DayArg(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class GoodWeatherArgs(BaseModel):
    voyage_id: str = Field(pattern=r"^V\d{2}$")
    max_beaufort: int = Field(default=4, ge=0, le=12)


class EmissionsArgs(BaseModel):
    group_by: str = Field(default="voyage", pattern=r"^(day|voyage)$")
    voyage_id: str | None = Field(default=None, pattern=r"^V\d{2}$")


class SinceArg(BaseModel):
    since: str | None = None


class CompareArgs(BaseModel):
    voyage_ids: list[str] = Field(min_length=2, max_length=5)


class SearchArgs(BaseModel):
    query: str = Field(min_length=2, max_length=300)


class NeighbourArgs(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    window: int = Field(default=2, ge=1, le=5)


SHIP_CODE = r"^SHIP-[A-Z]$"


class RealShipArg(BaseModel):
    ship: str = Field(pattern=SHIP_CODE)


class RealPassageArgs(BaseModel):
    ship: str = Field(pattern=SHIP_CODE)
    passage: int = Field(ge=1, le=99)


class WhatIfArgs(BaseModel):
    ship: str = Field(pattern=SHIP_CODE)
    max_beaufort: int | None = Field(default=None, ge=0, le=12)
    max_wave_m: float | None = Field(default=None, gt=0, le=10)
    warranted_kn: float | None = Field(default=None, gt=0, le=40)
    straits_break_a_day: bool = False


class SeaArgs(BaseModel):
    place: str | None = Field(default=None, min_length=2, max_length=80)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    day: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------- implementations


def list_voyages() -> dict[str, Any]:
    v = _q("SELECT * FROM voyages ORDER BY voyage_id")
    return {
        "voyages": [
            {
                "voyage_id": r.voyage_id,
                "route": f"{r.from_port} to {r.to_port}",
                "start": _date(r.start_date),
                "end": _date(r.end_date),
                "condition": r.condition,
                "days": int((pd.Timestamp(r.end_date) - pd.Timestamp(r.start_date)).days) + 1,
            }
            for r in v.itertuples()
        ],
        "count": len(v),
    }


def get_voyage_summary(voyage_id: str) -> dict[str, Any]:
    from app.main import voyage_summary_data

    s = voyage_summary_data(voyage_id)
    keep = [
        "voyage_id",
        "from_port",
        "to_port",
        "start_date",
        "end_date",
        "condition",
        "report_days",
        "distance_nm",
        "avg_speed_kn",
        "me_fuel_t",
        "expected_me_fuel_t",
        "excess_pct",
        "co2_t",
        "avg_beaufort",
        "open_findings",
        "days_excluded_for_errors",
    ]
    return {k: s[k] for k in keep}


def get_findings(
    voyage_id: str | None = None, severity: str | None = None, date_from: str | None = None, date_to: str | None = None
) -> dict[str, Any]:
    df = _q(
        """SELECT f.rule_id, f.severity, f.message, r.report_date, r.voyage_id, r.report_id
               FROM findings f JOIN noon_reports r USING (report_id)
               WHERE (? IS NULL OR r.voyage_id = ?) AND (? IS NULL OR f.severity = ?)
                 AND (? IS NULL OR r.report_date >= ?::DATE) AND (? IS NULL OR r.report_date <= ?::DATE)
               ORDER BY r.report_date""",
        [voyage_id, voyage_id, severity, severity, date_from, date_from, date_to, date_to],
    )
    from app.pipeline.rules import RULES

    counts = df.groupby("rule_id").size().to_dict()
    return {
        "total": len(df),
        "by_rule": {f"{k} {RULES[k]}": int(v) for k, v in counts.items()},
        "examples": [
            {
                "date": _date(r.report_date),
                "voyage_id": r.voyage_id,
                "report_id": int(r.report_id),
                "rule": r.rule_id,
                "severity": r.severity,
                "message": r.message,
            }
            for r in df.head(10).itertuples()
        ],
    }


def get_remarks(voyage_id: str | None = None, label: str | None = None) -> dict[str, Any]:
    df = _q(
        """SELECT r.report_date, r.voyage_id, r.remarks, l.labels, l.affected_hours, l.reason
               FROM remark_labels l JOIN noon_reports r USING (report_id)
               WHERE (? IS NULL OR r.voyage_id = ?) ORDER BY r.report_date""",
        [voyage_id, voyage_id],
    )
    if label:
        df = df[df["labels"].str.split(";").apply(lambda x: label in x)]
    elif not df.empty:
        df = df[df["labels"] != "none"]
    if df.empty:
        n = _q("SELECT count(*) AS n FROM remark_labels").iloc[0]["n"]
        return {
            "days": 0,
            "note": "No matching remarks."
            if n
            else "Remarks have not been interpreted yet. Run 'Process all' on the Inbox page.",
        }
    return {
        "days": len(df),
        "items": [
            {
                "date": _date(r.report_date),
                "voyage_id": r.voyage_id,
                "labels": r.labels.split(";"),
                "hours": _r(r.affected_hours),
                "reason": r.reason,
                "remark": r.remarks,
            }
            for r in df.head(12).itertuples()
        ],
    }


def get_performance_trend(date_from: str | None = None, date_to: str | None = None) -> dict[str, Any]:
    from app.analysis.run import get_meta

    meta = get_meta("analysis") or {}
    df = _q(
        """SELECT r.report_date, a.excess_pct_smoothed FROM analysis_daily a JOIN noon_reports r USING (report_id)
               WHERE a.excess_pct_smoothed IS NOT NULL
                 AND (? IS NULL OR r.report_date >= ?::DATE) AND (? IS NULL OR r.report_date <= ?::DATE)
               ORDER BY r.report_date""",
        [date_from, date_from, date_to, date_to],
    )
    trend = meta.get("trend", {})
    return {
        "current_excess_pct": _r(df["excess_pct_smoothed"].iloc[-1]) if len(df) else None,
        "current_period_slope_pct_per_month": (trend.get("current") or {}).get("slope_pct_per_month"),
        "segments": [
            {k: s[k] for k in ("start", "end", "slope_pct_per_month", "n_days")} for s in trend.get("segments", [])
        ],
        "detected_events": meta.get("events", []),
        "model_mape_pct": (meta.get("model") or {}).get("holdout_mape_pct"),
        "note": "Excess fuel is relative to a clean-hull baseline after allowing for speed, loading and weather.",
    }


def explain_day(date: str) -> dict[str, Any]:
    df = _q(
        """SELECT r.*, a.expected_fuel_t, a.excess_pct, a.excess_pct_smoothed, a.is_anomaly,
                      l.labels, l.affected_hours, l.reason
               FROM noon_reports r LEFT JOIN analysis_daily a USING (report_id)
               LEFT JOIN remark_labels l USING (report_id) WHERE r.report_date = ?::DATE""",
        [date],
    )
    if df.empty:
        return {"date": date, "note": "No noon report for this date (the ship was probably in port)."}
    r = df.iloc[0]
    f = _q("SELECT rule_id, severity, message FROM findings WHERE report_id = ?", [int(r.report_id)])
    return {
        "date": date,
        "report_id": int(r.report_id),
        "voyage_id": r.voyage_id,
        "condition": r.leg_status,
        "status": r.status,
        "speed_kn": _r(r.speed_kn),
        "distance_nm": _r(r.distance_nm, 0),
        "steaming_hours": _r(r.steaming_hours),
        "me_fuel_t": _r(r.me_fuel_t),
        "expected_me_fuel_t": _r(r.expected_fuel_t),
        "excess_pct": _r(r.excess_pct),
        "local_trend_excess_pct": _r(r.excess_pct_smoothed),
        "beaufort": None if pd.isna(r.beaufort) else int(r.beaufort),
        "wave_height_m": _r(r.wave_height_m),
        "me_load_pct": _r(r.me_load_pct),
        "rob_t": _r(r.rob_t),
        "remark": r.remarks,
        "remark_labels": r.labels.split(";") if isinstance(r.labels, str) else None,
        "remark_hours": _r(r.affected_hours),
        "flagged_as_anomaly": bool(r.is_anomaly) if not pd.isna(r.is_anomaly) else False,
        "findings": [{"rule": x.rule_id, "severity": x.severity, "message": x.message} for x in f.itertuples()],
    }


def neighbouring_days(date: str, window: int = 2) -> dict[str, Any]:
    df = _q(
        """SELECT r.report_date, r.speed_kn, r.me_fuel_t, r.beaufort, r.status, a.excess_pct
               FROM noon_reports r LEFT JOIN analysis_daily a USING (report_id)
               WHERE r.report_date BETWEEN ?::DATE - ? * INTERVAL 1 DAY AND ?::DATE + ? * INTERVAL 1 DAY
               ORDER BY r.report_date""",
        [date, window, date, window],
    )
    return {
        "days": [
            {
                "date": _date(r.report_date),
                "speed_kn": _r(r.speed_kn),
                "me_fuel_t": _r(r.me_fuel_t),
                "beaufort": None if pd.isna(r.beaufort) else int(r.beaufort),
                "excess_pct": _r(r.excess_pct),
                "status": r.status,
            }
            for r in df.itertuples()
        ]
    }


def good_weather_performance(voyage_id: str, max_beaufort: int = 4) -> dict[str, Any]:
    df = _q(
        """SELECT r.*, l.labels FROM noon_reports r LEFT JOIN remark_labels l USING (report_id)
               WHERE r.voyage_id = ? ORDER BY r.report_date""",
        [voyage_id],
    )
    if df.empty:
        return {"voyage_id": voyage_id, "note": "Voyage not found."}
    op = df["labels"].fillna("").str.split(";").apply(lambda x: bool(set(x) & OPERATIONAL))
    good = df[(df["beaufort"] <= max_beaufort) & (df["status"] != "error") & ~op & (df["steaming_hours"] >= 20)]
    from app.llm.rag import warranty

    w = warranty()
    if good.empty:
        return {"voyage_id": voyage_id, "good_weather_days": 0, "note": "No good-weather days on this voyage."}
    dist, hrs = float(good["distance_nm"].sum()), float(good["steaming_hours"].sum())
    fuel_day = float((good["me_fuel_t"] * 24 / good["steaming_hours"]).mean())
    speed = dist / hrs
    cond = df["leg_status"].iloc[0]
    ws, wf = w.get(f"{cond}_speed_kn"), w.get(f"{cond}_fuel_t_per_day")
    out: dict[str, Any] = {
        "voyage_id": voyage_id,
        "condition": cond,
        "max_beaufort": max_beaufort,
        "good_weather_days": len(good),
        "excluded_days_total": len(df) - len(good),
        "excluded_operational_days": int(op.sum()),
        "avg_speed_kn": round(speed, 2),
        "avg_me_fuel_t_per_day": round(fuel_day, 1),
        "warranted_speed_kn": ws,
        "warranted_fuel_t_per_day": wf,
        "speed_tolerance_kn": w.get("speed_tolerance_kn"),
        "fuel_tolerance_pct": w.get("fuel_tolerance_pct"),
    }
    if ws and wf:
        out["speed_shortfall_kn"] = round(max(0.0, ws - w.get("speed_tolerance_kn", 0) - speed), 2)
        allowed = wf * (1 + w.get("fuel_tolerance_pct", 0) / 100)
        out["fuel_allowed_t_per_day"] = round(allowed, 1)
        out["fuel_overconsumption_t_per_day"] = round(max(0.0, fuel_day - allowed), 1)
        out["speed_met"] = speed >= ws - w.get("speed_tolerance_kn", 0)
        out["fuel_met"] = fuel_day <= allowed
    return out


def get_emissions(group_by: str = "voyage", voyage_id: str | None = None) -> dict[str, Any]:
    from app.main import emissions

    e = emissions(group_by="voyage")
    rows = [r for r in e["rows"] if voyage_id in (None, r["voyage_id"])]
    total = round(sum(r["co2_t"] for r in rows), 1)
    return {
        "co2_t_total": total,
        "voyages": rows,
        "aer_label": e["aer_label"],
        "factor": "VLSFO 3.151 t CO2 per t fuel (IMO)",
    }


def get_fouling_cost(since: str | None = None) -> dict[str, Any]:
    from app.analysis.run import get_meta

    return dict((get_meta("analysis") or {}).get("fouling_cost", {}))


def compare_voyages(voyage_ids: list[str]) -> dict[str, Any]:
    out = []
    for v in voyage_ids:
        try:
            out.append(get_voyage_summary(v))
        except Exception:  # noqa: BLE001
            out.append({"voyage_id": v, "note": "not found"})
    return {"voyages": out}


def search_docs(query: str) -> dict[str, Any]:
    from app.llm.rag import search

    return {"passages": search(query, k=3)}


def check_report_weather(date: str) -> dict[str, Any]:
    """Check one noon report's Beaufort and wave height against model weather at its position."""
    df = _q(
        "SELECT report_date, lat, lon, beaufort, wave_height_m FROM noon_reports "
        "WHERE report_date = ? AND lat IS NOT NULL AND lon IS NOT NULL ORDER BY report_id LIMIT 1",
        [date],
    )
    if df.empty:
        return {"error": f"No noon report with a position on {date}."}
    r = df.iloc[0]
    bf = None if pd.isna(r["beaufort"]) else int(r["beaufort"])
    hs = _r(r["wave_height_m"], 2)
    return sea.check_reported_weather(float(r["lat"]), float(r["lon"]), _date(r["report_date"]), bf, hs)


# ---------------------------------------------------------------- registry

Tool = tuple[Callable[..., dict[str, Any]], type[BaseModel], str, str]

REGISTRY: dict[str, Tool] = {
    "list_voyages": (
        list_voyages,
        NoArgs,
        "List all voyages with route, dates and laden/ballast condition.",
        "Listing voyages",
    ),
    "get_voyage_summary": (
        get_voyage_summary,
        VoyageArg,
        "Distance, days, average speed, fuel actual vs expected, excess %, CO2 and open data issues for one voyage.",
        "Checking voyage summary",
    ),
    "get_findings": (
        get_findings,
        FindingsArgs,
        "Data-quality findings (validation errors and warnings), counts by "
        "rule and up to 10 examples. Filter by voyage, severity or dates.",
        "Checking data quality",
    ),
    "get_remarks": (
        get_remarks,
        RemarksArgs,
        "Interpreted master's remarks: cause labels (weather, engine, drifting, "
        "slow_steaming, passage), hours and reasons.",
        "Reading master's remarks",
    ),
    "get_performance_trend": (
        get_performance_trend,
        RangeArgs,
        "Hull and engine performance: current fuel above expected %, fouling slope %/month, detected hull cleaning.",
        "Checking performance trend",
    ),
    "explain_day": (
        explain_day,
        DayArg,
        "Everything about one day (YYYY-MM-DD): expected vs actual fuel, weather, load, remark, findings.",
        "Looking at the day",
    ),
    "good_weather_performance": (
        good_weather_performance,
        GoodWeatherArgs,
        "Speed and fuel on good-weather days only "
        "(BF <= max_beaufort, excluding operational days) compared with the charter-party "
        "warranty.",
        "Checking good-weather performance",
    ),
    "get_emissions": (
        get_emissions,
        EmissionsArgs,
        "CO2 totals per voyage and indicative carbon intensity (AER).",
        "Checking emissions",
    ),
    "get_fouling_cost": (
        get_fouling_cost,
        SinceArg,
        "Excess fuel, cost and CO2 caused by hull fouling, before and since the last hull cleaning.",
        "Calculating cost of fouling",
    ),
    "compare_voyages": (
        compare_voyages,
        CompareArgs,
        "Side-by-side summaries for 2 to 5 voyages.",
        "Comparing voyages",
    ),
    "search_docs": (
        search_docs,
        SearchArgs,
        "Search the charter-party clause, the noon-reporting SOP and the "
        "glossary. Returns passages with document and section.",
        "Searching documents",
    ),
    "neighbouring_days": (
        neighbouring_days,
        NeighbourArgs,
        "Speed, fuel, weather and excess % for the days around a date.",
        "Looking at neighbouring days",
    ),
    "check_report_weather": (
        check_report_weather,
        DayArg,
        "Compare the Beaufort force and wave height in the noon report of one date (YYYY-MM-DD) "
        "with model weather at the reported position, and say whether it changes the good-weather count.",
        "Checking the reported weather",
    ),
    "get_real_ships": (
        facts.real_ships,
        NoArgs,
        "The real ships tracked by AIS (codes SHIP-A, SHIP-C, ...): role, passages, good-weather days "
        "and Clause 29 results.",
        "Listing the real ships",
    ),
    "get_real_ship_assessment": (
        facts.real_ship_assessment,
        RealShipArg,
        "Clause 29 result for every passage of one real ship: good-weather speed, verdict, time lost "
        "and whether the verdict holds under all checks.",
        "Checking the real ship",
    ),
    "explain_real_passage": (
        facts.explain_real_passage,
        RealPassageArgs,
        "Why one passage of a real ship got its verdict: hours by reason and each good-weather day.",
        "Explaining the passage",
    ),
    "what_if_real": (
        facts.what_if_real,
        WhatIfArgs,
        "Rerun the Clause 29 assessment of a real ship with other terms (max Beaufort, max wave height, "
        "warranted speed, or straits breaking a day) and show which verdicts change.",
        "Rerunning with other terms",
    ),
    "sea_conditions": (
        sea.sea_conditions,
        SeaArgs,
        "Wind, Beaufort force, wave height and current at a sea area, port or position: now and the "
        "next 24 hours, or a past day (YYYY-MM-DD). Model data, not for navigation.",
        "Checking sea conditions",
    ),
}

ASK_TOOLS = [k for k in REGISTRY if k != "neighbouring_days"]
INVESTIGATE_TOOLS = ["explain_day", "get_remarks", "get_findings", "neighbouring_days", "get_performance_trend"]


def schema_for(name: str) -> dict[str, Any]:
    fn, model, desc, _ = REGISTRY[name]
    params = model.model_json_schema()
    params.pop("title", None)
    for p in params.get("properties", {}).values():
        p.pop("title", None)
        if "anyOf" in p:  # Optional[...] -> simple type for small models
            types = [x for x in p.pop("anyOf") if x.get("type") != "null"]
            p.update(types[0] if types else {"type": "string"})
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": params}}


def schemas(names: list[str]) -> list[dict[str, Any]]:
    return [schema_for(n) for n in names]


def plain_label(name: str) -> str:
    return REGISTRY[name][3] if name in REGISTRY else name


def run(name: str, args: dict[str, Any] | None) -> dict[str, Any]:
    """Validate arguments and run a tool. Errors are returned as data so the model can repair."""
    if name not in REGISTRY:
        return {"error": f"Unknown tool '{name}'. Available: {', '.join(REGISTRY)}"}
    fn, model, _, _ = REGISTRY[name]
    clean = {k: v for k, v in (args or {}).items() if v not in (None, "", [])}
    if "voyage_id" in clean and isinstance(clean["voyage_id"], str):
        clean["voyage_id"] = _norm_voyage(clean["voyage_id"])
    if isinstance(clean.get("ship"), str):
        m = re.search(r"(?:SHIP)?[\s_-]*([A-Z])\s*$", clean["ship"].strip().upper())
        clean["ship"] = f"SHIP-{m.group(1)}" if m else clean["ship"]
    if "voyage_ids" in clean:
        clean["voyage_ids"] = [_norm_voyage(v) for v in clean["voyage_ids"]]
    try:
        parsed = model.model_validate(clean)
    except ValidationError as exc:
        return {"error": f"Invalid arguments for {name}: {exc.errors()[0]['loc']} {exc.errors()[0]['msg']}"}
    try:
        return fn(**parsed.model_dump(exclude_none=True))
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{name} failed: {exc}"}


def _norm_voyage(v: str) -> str:
    m = re.search(r"(\d+)", v)
    return f"V{int(m.group(1)):02d}" if m else v
