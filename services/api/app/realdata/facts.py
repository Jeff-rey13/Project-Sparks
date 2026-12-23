"""Small, pre-computed facts about the real ships for the LLM tools and the claim memo (D28).

Every number here comes from the Phase 3 tables or from rerunning `clause.assess`; the model only reads
them. Ships are known by code only.
"""

from __future__ import annotations

from typing import Any

import duckdb
import pandas as pd

from app.realdata import clause, store

ASSESSED = ("meets_warranty", "below_warranty")
NO_DATA = "No real-ship data on this machine. Build it with make ais-fetch, ais-build, ais-weather and ais-assess."
VERDICT_TEXT = {
    "meets_warranty": "meets the warranty",
    "below_warranty": "falls below the warranty",
    "not_assessable_slow_steaming": "not assessed: median speed suggests slow steaming on orders",
    "not_assessable_no_gw_day": "not assessed: no 24-hour good-weather day",
}


def _r(v: Any, nd: int = 2) -> float | None:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    return round(float(v), nd)


def _tables(ship: str | None = None) -> dict[str, pd.DataFrame] | None:
    path = store.db_path()
    if not path.exists():
        return None
    con = duckdb.connect(str(path), read_only=True)
    try:
        have = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
        need = {"passage_assessment", "gw_days", "hour_assessment", "ship_weather", "passages"}
        if not need <= have:
            return None
        where, params = ("WHERE ship = ?", [ship]) if ship else ("", [])
        return {t: con.execute(f"SELECT * FROM {t} {where}", params).df() for t in need}
    finally:
        con.close()


def _code(ship: str) -> str:
    s = ship.strip().upper().replace(" ", "-")
    return s if s.startswith("SHIP-") else f"SHIP-{s[-1:]}"


def _passage_row(p: Any) -> dict[str, Any]:
    row = {
        "passage": int(p.passage),
        "start": str(pd.Timestamp(p.start).date()),
        "end": str(pd.Timestamp(p.end).date()),
        "distance_nm": _r(p.distance_nm, 0),
        "median_speed_kn": _r(p.median_sog_kn, 1),
        "verdict": VERDICT_TEXT.get(p.status, p.status),
        "good_weather_days": int(p.gw_days),
        "good_weather_days_if_straits_break_a_day": int(p.gw_days_strict),
        "good_weather_speed_kn": _r(p.gw_speed_kn),
        "speed_through_water_kn": _r(p.gw_speed_stw_kn),
        "good_weather_speed_second_opinion_weather_kn": _r(p.gw_speed_second_weather_kn),
        "time_lost_h": _r(p.time_lost_h, 1),
        "claim_only_if_warranty_above_kn": _r(p.claim_if_warranty_above_kn),
        "verdict_holds_under_all_checks": bool(p.robust),
    }
    if p.status not in ASSESSED:  # robustness only means something for an assessed passage
        row.pop("verdict_holds_under_all_checks")
    return row


def real_ships() -> dict[str, Any]:
    t = _tables()
    if t is None:
        return {"error": NO_DATA}
    pa = t["passage_assessment"]
    ships = []
    for code, g in pa.groupby("ship"):
        role, about = clause.CHOSEN.get(str(code), ("", ""))
        ok = g[g["status"].isin(["meets_warranty", "below_warranty"])]
        ships.append(
            {
                "ship": code,
                "role": role,
                "about": about,
                "passages": len(g),
                "passages_assessed": len(ok),
                "passages_below_warranty": int((g["status"] == "below_warranty").sum()),
                "good_weather_days": int(g["gw_days"].sum()),
                "lowest_good_weather_speed_kn": _r(ok["gw_speed_kn"].min()) if len(ok) else None,
            }
        )
    return {"ships": ships, "terms": clause.terms(), "period": "June 2026", "area": "Danish waters (DMA AIS)"}


def real_ship_assessment(ship: str) -> dict[str, Any]:
    code = _code(ship)
    t = _tables(code)
    if t is None:
        return {"error": NO_DATA}
    pa = t["passage_assessment"].sort_values("passage")
    if pa.empty:
        return {"error": f"Unknown ship {code}. Ships: {', '.join(clause.CHOSEN)}"}
    role, about = clause.CHOSEN.get(code, ("", ""))
    return {
        "ship": code,
        "role": role,
        "about": about,
        "terms": clause.terms(),
        "passages": [_passage_row(p) for p in pa.itertuples()],
    }


def explain_real_passage(ship: str, passage: int) -> dict[str, Any]:
    code = _code(ship)
    t = _tables(code)
    if t is None:
        return {"error": NO_DATA}
    pa = t["passage_assessment"]
    row = pa[pa["passage"] == passage]
    if row.empty:
        return {"error": f"{code} has passages {sorted(pa['passage'].astype(int).tolist())}"}
    h = t["hour_assessment"]
    h = h[h["passage"] == passage]
    counts = h["status"].value_counts()
    days = t["gw_days"][t["gw_days"]["passage"] == passage].sort_values("start")
    return {
        "ship": code,
        **_passage_row(next(row.itertuples())),
        "hours_by_status": {clause.REASON_TEXT.get(k, k): int(v) for k, v in counts.items()},
        "good_weather_day_list": [
            {
                "start_utc": str(pd.Timestamp(d.start))[:16],
                "speed_kn": _r(d.speed_kn),
                "hours_with_speed": int(d.speed_hours),
                "max_beaufort": int(d.max_bf),
                "max_wave_m": _r(d.max_hs_m),
                "weather_sources_agree": bool(d.sources_agree),
            }
            for d in days.itertuples()
        ],
    }


def what_if_real(
    ship: str,
    max_beaufort: float | None = None,
    max_wave_m: float | None = None,
    warranted_kn: float | None = None,
    straits_break_a_day: bool = False,
) -> dict[str, Any]:
    """Rerun the Clause 29 assessment for one ship with changed terms and report what changes."""
    code = _code(ship)
    t = _tables(code)
    if t is None:
        return {"error": NO_DATA}
    if t["passages"].empty:
        return {"error": f"Unknown ship {code}"}
    changed = {
        k: v
        for k, v in {"max_beaufort": max_beaufort, "max_wave_m": max_wave_m, "warranted_kn": warranted_kn}.items()
        if v is not None
    }
    after = clause.assess(t["ship_weather"], t["passages"], strict=straits_break_a_day, **changed)["passage_assessment"]
    before = t["passage_assessment"].set_index("passage")
    rows = []
    for p in after.sort_values("passage").itertuples():
        b = before.loc[p.passage]
        rows.append(
            {
                "passage": int(p.passage),
                "verdict_before": VERDICT_TEXT.get(b["status"], b["status"]),
                "verdict_after": VERDICT_TEXT.get(p.status, p.status),
                "good_weather_days_before": int(b["gw_days"]),
                "good_weather_days_after": int(p.gw_days),
                "good_weather_speed_before_kn": _r(b["gw_speed_kn"]),
                "good_weather_speed_after_kn": _r(p.gw_speed_kn),
                "time_lost_after_h": _r(p.time_lost_h, 1),
            }
        )
    return {
        "ship": code,
        "terms_before": clause.terms(),
        "terms_after": clause.terms(**changed),
        "straits_break_a_day": straits_break_a_day,
        "passages_changed": sum(r["verdict_before"] != r["verdict_after"] for r in rows),
        "good_weather_days_before": int(before["gw_days"].sum()),
        "good_weather_days_after": int(after["gw_days"].sum()),
        "passages": rows,
    }


def claim_input(ship: str) -> dict[str, Any]:
    """Everything the claim memo may say, decided in code: the verdict line, the evidence, the points the
    owners would raise, and the uncertainties that must be stated."""
    a = real_ship_assessment(ship)
    if "error" in a:
        return a
    return claim_input_from(a["ship"], a["terms"], a["passages"])


def claim_input_from(code: str, terms: dict[str, float], passages: list[dict[str, Any]]) -> dict[str, Any]:
    assessed = [p for p in passages if p["verdict"] in (VERDICT_TEXT["meets_warranty"], VERDICT_TEXT["below_warranty"])]
    below = [p for p in assessed if p["verdict"] == VERDICT_TEXT["below_warranty"]]
    fragile = [p for p in assessed if not p["verdict_holds_under_all_checks"]]
    slow = [p for p in passages if p["verdict"] == VERDICT_TEXT["not_assessable_slow_steaming"]]
    none = [p for p in passages if p["verdict"] == VERDICT_TEXT["not_assessable_no_gw_day"]]
    n = len(assessed)
    which = (
        "the one assessed passage" if n == 1 else "both assessed passages" if n == 2 else f"all {n} assessed passages"
    )
    if not assessed and slow and len(slow) == len(passages):
        verdict = (
            f"Verdict: no assessment possible for {code}: every passage is excluded as likely slow steaming "
            "on orders (Clause 29.3)."
        )
    elif not assessed:
        verdict = f"Verdict: no assessment possible for {code}: no passage has a good-weather day that counts."
    elif below:
        total = round(sum(p["time_lost_h"] or 0 for p in below), 1)
        verdict = (
            f"Verdict: possible speed claim against {code}: {len(below)} of {n} assessed passages "
            f"{'falls' if len(below) == 1 else 'fall'} below the warranty, {total} hours lost in total."
        )
    else:
        verdict = f"Verdict: no speed claim against {code}: {which} meet{'s' if n == 1 else ''} the warranty."
    owners = []
    for p in slow:
        owners.append(
            {
                "passage": p["passage"],
                "point": "Median speed suggests slow steaming on charterers' orders, excluded by Clause 29.3.",
                "median_speed_kn": p["median_speed_kn"],
            }
        )
    for p in fragile:
        owners.append(
            {
                "passage": p["passage"],
                "point": "The verdict changes with the second-opinion weather or the current-corrected speed.",
                "good_weather_speed_kn": p["good_weather_speed_kn"],
                "speed_through_water_kn": p["speed_through_water_kn"],
                "second_opinion_weather_speed_kn": p["good_weather_speed_second_opinion_weather_kn"],
            }
        )
    for p in below:
        if p["good_weather_days_if_straits_break_a_day"] == 0:
            owners.append(
                {
                    "passage": p["passage"],
                    "point": "Its good-weather days include strait hours; if a strait ends a good-weather day, "
                    "no day remains (Clause 29.1 and 29.3).",
                }
            )
        if p["good_weather_days"] == 1:
            owners.append({"passage": p["passage"], "point": "The verdict rests on a single 24-hour day."})
    uncertainty = [
        "Weather is model data (ERA5, DWD EWAM), not observations at the ship.",
        "Ordered slow steaming cannot be seen in AIS; the charterers' orders are needed.",
        "Straits are rough boxes; official traffic separation scheme limits are not applied.",
    ]
    return {
        "ship": code,
        "verdict_line": verdict,
        "terms": {
            "warranted_speed_kn": terms["warranted_kn"],
            "tolerance_kn": terms["tolerance_kn"],
            "threshold_kn": terms["threshold_kn"],
            "max_beaufort": terms.get("max_beaufort"),
            "max_wave_m": terms.get("max_wave_m"),
        },
        "passage_numbers": sorted(p["passage"] for p in passages),
        "assessed_passages": assessed,
        "passages_below_warranty": [p["passage"] for p in below],
        "passages_not_assessed": [{"passage": p["passage"], "reason": p["verdict"]} for p in slow + none],
        "owners_points": owners,
        "uncertainty": uncertainty,
        "must_mention_passages": sorted({p["passage"] for p in below + fragile + slow}),
    }
