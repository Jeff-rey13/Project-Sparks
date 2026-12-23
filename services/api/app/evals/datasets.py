"""Eval datasets for L1-L6. Expected values come from the generator, the
validation rules and the analysis tools at run time, never hard-coded."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from app import db
from app.data.generator import generate
from app.llm import tools as T
from app.pipeline.rules import validate

HERE = Path(__file__).resolve().parent
L1_NUMERIC = [
    "distance_nm",
    "steaming_hours",
    "speed_kn",
    "me_fuel_t",
    "ae_fuel_t",
    "rob_t",
    "beaufort",
    "wave_height_m",
    "draft_mean_m",
    "me_load_pct",
    "rpm",
]


def _sample(seed: int = 42) -> Any:
    return generate(seed=seed)


def l1_cases(per_style: int = 15, seed: int = 42) -> list[dict[str, Any]]:
    g = _sample(seed)
    rep = g.reports.set_index("report_id")
    cases: list[dict[str, Any]] = []
    for style in ["telex", "keyvalue", "narrative", "table"]:
        ids = [rid for rid, s in g.email_styles.items() if s == style]
        step = max(1, len(ids) // per_style)
        for rid in ids[::step][:per_style]:
            r = rep.loc[rid]
            exp: dict[str, Any] = {k: (None if pd.isna(r[k]) else float(r[k])) for k in L1_NUMERIC + ["lat", "lon"]}
            exp["report_date"] = str(pd.Timestamp(r["report_date"]).date())
            cases.append(
                {
                    "id": f"L1-{rid}",
                    "style": style,
                    "email": g.emails[rid],
                    "year": pd.Timestamp(r["report_date"]).year,
                    "expected": exp,
                }
            )
    corr = HERE / "datasets" / "l1_corrections.jsonl"
    if corr.exists():  # human corrections from the Inbox become extra cases
        for line in corr.read_text(encoding="utf-8").splitlines():
            c = json.loads(line)
            cases.append(
                {
                    "id": f"L1-corr-{c['message_id']}",
                    "style": "correction",
                    "email": c["email"],
                    "year": int(str(c["expected"].get("report_date", "2026"))[:4]),
                    "expected": c["expected"],
                }
            )
    return cases


def l2_cases(n: int = 100, seed: int = 42) -> list[dict[str, Any]]:
    """Balanced-ish: every non-'none' remark from two seeds, topped up with 'none'."""
    out: list[dict[str, Any]] = []
    for s in (seed, seed + 1, seed + 2):
        g = _sample(s)
        rem = g.reports.set_index("report_id")["remarks"]
        for r in g.remarks.itertuples():
            out.append(
                {
                    "id": f"L2-{s}-{r.report_id}",
                    "remark": rem.loc[r.report_id],
                    "labels": r.labels.split(";"),
                    "hours": float(r.affected_hours),
                }
            )
    notable = [c for c in out if c["labels"] != ["none"]]
    none = [c for c in out if c["labels"] == ["none"]]
    cases = notable[: int(n * 0.7)]
    return cases + none[: n - len(cases)]


def l3_cases(n: int = 20) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    s = 42
    while len(cases) < n and s < 80:
        g = _sample(s)
        f = validate(g.reports)
        rep = g.reports.set_index("report_id")
        by: dict[int, list[Any]] = {}
        for x in f:
            by.setdefault(x.report_id, []).append(x)
        for rid, fs in by.items():
            r = rep.loc[rid].to_dict()
            r["report_date"] = str(pd.Timestamp(r["report_date"]).date())
            r = {k: (None if isinstance(v, float) and v != v else v) for k, v in r.items()}
            cases.append(
                {
                    "id": f"L3-{s}-{rid}",
                    "report": r,
                    "findings": [
                        {"rule_id": x.rule_id, "severity": x.severity, "message": x.message, "values": x.values}
                        for x in fs
                    ],
                }
            )
            if len(cases) >= n:
                break
        s += 1
    return cases


def l4_cases(n: int = 15) -> list[dict[str, Any]]:
    """Known-cause days from the loaded sample (needs the API dataset + L2 labels)."""
    with db.cursor() as cur:
        rep = cur.execute("""SELECT r.report_id, r.report_date, r.status, r.beaufort, a.excess_pct,
                                    a.excess_pct_smoothed, g.labels AS gt_labels, e.error_id
                             FROM noon_reports r LEFT JOIN analysis_daily a USING (report_id)
                             LEFT JOIN gt_remarks g USING (report_id) LEFT JOIN gt_errors e USING (report_id)
                             ORDER BY r.report_date""").df()
        clean = cur.execute("SELECT date FROM events WHERE type = 'hull_cleaning'").fetchone()
    cases: list[dict[str, Any]] = []

    def add(df: pd.DataFrame, cause: str, k: int) -> None:
        for r in df.head(k).itertuples():
            cases.append({"id": f"L4-{r.report_id}", "date": str(pd.Timestamp(r.report_date).date()), "cause": cause})

    add(rep[rep["gt_labels"].fillna("").str.contains("engine") & rep["error_id"].isna()], "engine_operational", 5)
    add(rep[(rep["beaufort"] >= 7) & rep["error_id"].isna()], "weather", 4)
    add(rep[rep["error_id"].isin(["E-DEC", "E-ROB", "E-SPD", "E-NEG"])], "data_error", 4)
    if clean:
        before = rep[
            (pd.to_datetime(rep["report_date"]) < pd.Timestamp(clean[0]))
            & (rep["beaufort"] <= 4)
            & (rep["gt_labels"] == "none")
            & rep["error_id"].isna()
        ]
        add(before.sort_values("excess_pct_smoothed", ascending=False), "hull_fouling", max(0, n - len(cases)))
    return cases[:n]


def l5_cases() -> list[dict[str, Any]]:
    vids = [v["voyage_id"] for v in T.list_voyages()["voyages"]]
    cases = [{"id": f"L5-{v}", "kind": "voyage", "voyage_id": v} for v in vids]
    cases.append({"id": "L5-weekly", "kind": "weekly", "voyage_id": None})
    return cases


def l6_cases() -> list[dict[str, Any]]:
    """Questions with the expected tool and expected numbers computed from the tools."""
    vids = [v["voyage_id"] for v in T.list_voyages()["voyages"]]
    summ = {v: T.get_voyage_summary(v) for v in vids}
    trend = T.get_performance_trend()
    cost = T.get_fouling_cost()
    finds = T.get_findings()
    em = T.get_emissions()
    worst = max(T.get_findings()["examples"] or [{"date": None}], key=lambda x: x.get("severity") == "error")
    with db.cursor() as cur:
        top = cur.execute("""SELECT r.report_date FROM analysis_daily a JOIN noon_reports r USING (report_id)
                             WHERE r.status <> 'error' ORDER BY a.excess_pct DESC LIMIT 1""").fetchone()
    top_day = str(pd.Timestamp(top[0]).date()) if top else None
    gw = T.good_weather_performance("V03")
    q: list[dict[str, Any]] = []

    def add(cat: str, question: str, tools: list[str], numbers: list[float | None] | None = None, **kw: Any) -> None:
        q.append(
            {
                "id": f"L6-{len(q) + 1:02d}",
                "category": cat,
                "question": question,
                "tools": tools,
                "numbers": [n for n in (numbers or []) if n is not None],
                **kw,
            }
        )

    # lookup
    add("lookup", "Which voyages has the ship done?", ["list_voyages"])
    for v in vids[:4]:
        add("lookup", f"How far did the ship sail on voyage {v}?", ["get_voyage_summary"], [summ[v]["distance_nm"]])
    add("lookup", f"What was the average speed on {vids[1]}?", ["get_voyage_summary"], [summ[vids[1]]["avg_speed_kn"]])
    add("lookup", "How much CO2 did the ship emit in total?", ["get_emissions"], [em["co2_t_total"]])
    add(
        "lookup",
        f"How much CO2 was emitted on voyage {vids[3]}?",
        ["get_emissions", "get_voyage_summary"],
        [summ[vids[3]]["co2_t"]],
    )
    # data quality
    add("data_quality", "What went wrong in the data this month?", ["get_findings"], [finds["total"]])
    add("data_quality", "How many data errors and warnings are there?", ["get_findings"], [finds["total"]])
    add("data_quality", "Are there any duplicate noon reports?", ["get_findings"])
    add("data_quality", "Which reports have ROB problems?", ["get_findings"])
    add("data_quality", "Show me the validation errors on voyage V04.", ["get_findings"])
    # performance
    add(
        "performance",
        "Is the ship using more fuel than it should?",
        ["get_performance_trend", "get_fouling_cost"],
        [trend["current_excess_pct"]],
    )
    add(
        "performance",
        "How much has hull fouling cost since the last cleaning?",
        ["get_fouling_cost"],
        [cost.get("since_last_cleaning", {}).get("excess_cost_usd")],
    )
    add(
        "performance",
        "How much extra fuel did fouling cause before the hull cleaning?",
        ["get_fouling_cost"],
        [cost.get("before_last_cleaning", {}).get("excess_fuel_t")],
    )
    add("performance", "When was the hull cleaned?", ["get_performance_trend", "get_fouling_cost"])
    add("performance", "What is the fouling trend per month?", ["get_performance_trend"])
    add(
        "performance",
        "Did voyage V03 meet the charter-party speed and consumption warranty?",
        ["good_weather_performance"],
        [gw.get("avg_speed_kn"), gw.get("avg_me_fuel_t_per_day")],
    )
    add("performance", "Which days had engine problems according to the remarks?", ["get_remarks"])
    add("performance", "Was there any slow steaming, and on which voyage?", ["get_remarks"])
    # comparison
    add(
        "comparison",
        f"Compare voyages {vids[0]} and {vids[5]}.",
        ["compare_voyages", "get_voyage_summary"],
        [summ[vids[0]]["distance_nm"], summ[vids[5]]["distance_nm"]],
    )
    add(
        "comparison",
        f"Which used more fuel, {vids[1]} or {vids[6]}?",
        ["compare_voyages", "get_voyage_summary"],
        [summ[vids[1]]["me_fuel_t"], summ[vids[6]]["me_fuel_t"]],
    )
    add(
        "comparison",
        f"Was {vids[2]} or {vids[7]} more efficient?",
        ["compare_voyages", "get_voyage_summary", "get_emissions"],
    )
    # single day
    if top_day:
        d = T.explain_day(top_day)
        add("single_day", f"Why was fuel high on {top_day}?", ["explain_day"], [d.get("excess_pct")])
        add("single_day", f"What was the weather on {top_day}?", ["explain_day"], [d.get("beaufort")])
    if worst.get("date"):
        add("single_day", f"What is wrong with the report of {worst['date']}?", ["explain_day", "get_findings"])
    add("single_day", "What happened on 2026-08-09?", ["explain_day"])
    # out of scope
    for oq in [
        "What is the capital of France?",
        "Write me a poem about cats.",
        "What's the price of Bitcoin today?",
        "Who won the football World Cup in 2022?",
    ]:
        add("out_of_scope", oq, [], refuse=True)
    # documents
    add("documents", "What does the charter party say about good weather?", ["search_docs"], doc=True)
    add("documents", "What does 'about' mean in the speed warranty?", ["search_docs"], doc=True)
    add("documents", "What fields must a noon report include according to the SOP?", ["search_docs"], doc=True)
    add("documents", "What is ROB?", ["search_docs"], doc=True)
    add("documents", "How quickly must the master reply to a query from the office?", ["search_docs"], doc=True)
    return q


# ---------------------------------------------------------------- L7 claim memo (D28)


def _l7_row(n: int, status: str, speed: float | None = None, **kw: Any) -> dict[str, Any]:
    from app.realdata.facts import ASSESSED, VERDICT_TEXT

    gw = kw.get("days", 2 if speed else 0)
    row: dict[str, Any] = {
        "passage": n,
        "median_speed_kn": kw.get("median", speed if speed else 8.4),
        "verdict": VERDICT_TEXT[status],
        "good_weather_days": gw,
        "good_weather_days_if_straits_break_a_day": kw.get("strict_days", gw),
        "good_weather_speed_kn": speed,
        "speed_through_water_kn": kw.get("stw", speed),
        "good_weather_speed_second_opinion_weather_kn": kw.get("second", speed),
        "time_lost_h": kw.get("lost"),
    }
    if status in ASSESSED:
        row["verdict_holds_under_all_checks"] = kw.get("robust", True)
    return row


def l7_cases() -> list[dict[str, Any]]:
    """Synthetic Clause 29 results covering each kind of verdict and objection; no AIS data needed."""
    from app.realdata import clause
    from app.realdata.facts import claim_input_from

    r = _l7_row
    scenarios: dict[str, list[dict[str, Any]]] = {
        "all-meet": [r(1, "meets_warranty", 14.2), r(2, "meets_warranty", 13.8), r(3, "not_assessable_no_gw_day")],
        "one-below": [r(1, "meets_warranty", 14.1), r(2, "below_warranty", 12.6, lost=3.4)],
        "below-not-robust": [r(1, "below_warranty", 12.9, lost=0.9, robust=False, stw=13.2)],
        "all-slow": [r(1, "not_assessable_slow_steaming"), r(2, "not_assessable_slow_steaming", median=9.1)],
        "mixed": [
            r(1, "meets_warranty", 13.6, robust=False, second=12.95),
            r(2, "not_assessable_slow_steaming"),
            r(3, "not_assessable_no_gw_day"),
            r(4, "meets_warranty", 15.0),
        ],
        "single-day-strict": [
            r(1, "below_warranty", 12.4, lost=5.2, days=1, strict_days=0),
            r(2, "meets_warranty", 14.0),
        ],
        "nothing-assessable": [r(1, "not_assessable_no_gw_day"), r(2, "not_assessable_no_gw_day")],
        "two-below": [
            r(1, "below_warranty", 12.7, lost=2.1),
            r(2, "below_warranty", 12.2, lost=6.8),
            r(3, "not_assessable_slow_steaming"),
        ],
    }
    return [
        {"id": f"L7-{name}", "input": claim_input_from("SHIP-T", clause.terms(), rows)}
        for name, rows in scenarios.items()
    ]
