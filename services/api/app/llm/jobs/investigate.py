"""L4: anomaly investigator. Plans tool calls (up to 5 rounds), then returns a
structured verdict with ranked causes, evidence, confidence and an action."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Any

from app.llm import cache, prompts
from app.llm import tools as T
from app.llm.grounding import check_grounding
from app.llm.orchestrator import run_tools_loop
from app.llm.providers import ollama

JOB = "investigate"
CAUSES = ["weather", "hull_fouling", "engine_operational", "data_error"]
CAUSE_LABELS = {
    "weather": "Weather",
    "hull_fouling": "Hull fouling",
    "engine_operational": "Engine or operational",
    "data_error": "Data error",
}

VERDICT_SCHEMA = {
    "type": "object",
    "properties": {
        "causes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "cause": {"type": "string", "enum": CAUSES},
                    "evidence": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["cause", "evidence"],
            },
        },
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
        "confidence_reason": {"type": "string"},
        "action": {"type": "string"},
    },
    "required": ["causes", "confidence", "confidence_reason", "action"],
}


def investigate(
    date: str, *, model: str | None = None, version: str | None = None, use_cache: bool = True, think: bool = False
) -> Iterator[dict[str, Any]]:
    p = prompts.load(JOB, version)
    model = model or ollama.LLM_MODEL
    t0 = time.perf_counter()
    day = T.explain_day(date)
    k = cache.key(JOB, p["version"], model, {"date": date, "day": day, "think": think})
    hit = cache.get(k) if use_cache else None
    if hit:
        for ev in hit["events"]:
            yield ev
        f = hit["final"]
        v = (
            f["verdict"]
            if f.get("verdict", {}).get("model_top_cause") is None
            else {**f["verdict"], "top_cause": f["verdict"]["model_top_cause"]}
        )
        yield {**f, "verdict": apply_evidence_rules(v, day), "stats": {**f.get("stats", {}), "cached": True}}
        return
    events: list[dict[str, Any]] = []
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": p["system"]},
        {"role": "user", "content": f"Investigate {date}."},
    ]
    used: list[dict[str, Any]] = []
    summary = ""
    try:
        for ev in run_tools_loop(
            messages, T.INVESTIGATE_TOOLS, max_rounds=5, model=model, temperature=0.0, think=think, final_stream=False
        ):
            if ev["type"] == "_final_raw":
                used, summary = ev["tools_used"], ev["text"]
            else:
                events.append(ev)
                yield ev
        if not any(u["name"] == "explain_day" for u in used):  # guarantee the core evidence
            used.insert(0, {"name": "explain_day", "args": {"date": date}, "result": day})
        evidence = [{"tool": u["name"], "args": u["args"], "result": u["result"]} for u in used]
        yield {"type": "status", "text": "Weighing the evidence…"}
        vmsgs = [
            {"role": "system", "content": p["verdict_system"]},
            {
                "role": "user",
                "content": json.dumps({"date": date, "evidence": evidence, "investigator_notes": summary}, default=str)[
                    :9000
                ],
            },
        ]
        raw, stats = ollama.chat_json(vmsgs, VERDICT_SCHEMA, model=model, temperature=0.0)
    except ollama.LLMUnavailable as exc:
        yield {"type": "error", "message": str(exc)}
        return
    verdict = apply_evidence_rules(clean_verdict(raw), day)
    text = " ".join(" ".join(c["evidence"]) for c in verdict["causes"]) + " " + verdict["confidence_reason"]
    g = check_grounding(text, [u["result"] for u in used])
    final = {
        "type": "final",
        "date": date,
        "verdict": verdict,
        "grounding": {"ok": g.ok, "checked": g.checked, "violations": g.violations, "reprompted": False},
        "tools_used": [u["name"] for u in used],
        "stats": {
            **stats,
            "total_s": round(time.perf_counter() - t0, 1),
            "prompt_version": p["version"],
            "model": model,
            "think": think,
        },
    }
    cache.put(k, JOB, p["version"], model, {"events": events, "final": final})
    yield final


OPERATIONAL_LABELS = {"engine", "drifting", "slow_steaming", "passage"}


def rule_cause(day: dict[str, Any]) -> tuple[str, str] | None:
    """Causes that follow from the computed evidence alone (code decides, the model explains).

    - An error-status report can't be trusted, so any excess is first a data problem.
    - A clean report (no findings) in calm weather (BF <= 4) with no operational or weather
      remark leaves hull and propeller condition as the explanation for excess fuel.
    """
    labels = set(day.get("remark_labels") or [])
    if day.get("status") == "error":
        return "data_error", "The report has an error-level validation finding, so its fuel figure can't be trusted."
    if (
        day.get("status") == "ok"
        and (day.get("beaufort") or 0) <= 4
        and not labels & (OPERATIONAL_LABELS | {"weather"})
    ):
        return "hull_fouling", "Calm weather, no data issue and no operational remark: excess points to hull condition."
    return None


def apply_evidence_rules(verdict: dict[str, Any], day: dict[str, Any]) -> dict[str, Any]:
    r = rule_cause(day)
    if not r or verdict["top_cause"] == r[0]:
        return {**verdict, "rule": None}
    cause, why = r
    causes = sorted(verdict["causes"], key=lambda c: c["cause"] != cause)  # stable: moves `cause` first
    return {**verdict, "causes": causes, "top_cause": cause, "rule": why, "model_top_cause": verdict["top_cause"]}


def clean_verdict(raw: dict[str, Any]) -> dict[str, Any]:
    seen: list[dict[str, Any]] = []
    for c in raw.get("causes") or []:
        if c.get("cause") in CAUSES and c["cause"] not in [s["cause"] for s in seen]:
            seen.append(
                {
                    "cause": c["cause"],
                    "label": CAUSE_LABELS[c["cause"]],
                    "evidence": [str(e)[:240] for e in (c.get("evidence") or [])][:3],
                }
            )
    for c in CAUSES:
        if c not in [s["cause"] for s in seen]:
            seen.append({"cause": c, "label": CAUSE_LABELS[c], "evidence": []})
    return {
        "causes": seen,
        "top_cause": seen[0]["cause"],
        "confidence": raw.get("confidence") if raw.get("confidence") in ("low", "medium", "high") else "low",
        "confidence_reason": str(raw.get("confidence_reason") or "")[:300],
        "action": str(raw.get("action") or "")[:200],
    }
