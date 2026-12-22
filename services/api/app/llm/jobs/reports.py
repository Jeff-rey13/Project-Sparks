"""L5: report writer (charterer voyage report, weekly technical brief)."""

from __future__ import annotations

import json
from typing import Any

from app.llm import cache, prompts
from app.llm import tools as T
from app.llm.grounding import check_grounding
from app.llm.providers import ollama

JOB = "reports"


def voyage_input(voyage_id: str) -> dict[str, Any]:
    s = T.get_voyage_summary(voyage_id)
    e = T.get_emissions(voyage_id=voyage_id)
    s["aer_g_per_dwt_nm_indicative"] = e["voyages"][0]["aer_g_per_dwt_nm"] if e["voyages"] else None
    if s.get("me_fuel_t") is not None and s.get("expected_me_fuel_t") is not None:
        # pre-computed so the model never has to do arithmetic
        s["me_fuel_difference_vs_expected_t"] = round(s["me_fuel_t"] - s["expected_me_fuel_t"], 1)
    rem = T.get_remarks(voyage_id=voyage_id)
    s["notable_remarks"] = [
        {"date": r["date"], "labels": r["labels"], "reason": r["reason"]} for r in rem.get("items", [])[:5]
    ]
    return s


def weekly_input() -> dict[str, Any]:
    trend = T.get_performance_trend()
    cost = T.get_fouling_cost()
    findings = T.get_findings()
    return {
        "performance": {
            k: trend[k]
            for k in ("current_excess_pct", "current_period_slope_pct_per_month", "segments", "detected_events")
        },
        "fouling_cost": cost,
        "data_quality": {
            "total_findings": findings["total"],
            "by_rule": findings["by_rule"],
            "examples": findings["examples"][:4],
        },
    }


def write(
    kind: str,
    voyage_id: str | None = None,
    *,
    model: str | None = None,
    version: str | None = None,
    use_cache: bool = True,
) -> dict[str, Any]:
    p = prompts.load(JOB, version)
    model = model or ollama.LLM_MODEL
    inp = voyage_input(voyage_id or "V01") if kind == "voyage" else weekly_input()
    k = cache.key(JOB, p["version"], model, {"kind": kind, "input": inp})
    out = cache.get(k) if use_cache else None
    stats: dict[str, Any] = {"cached": out is not None}
    if out is None:
        system = p["voyage_system"] if kind == "voyage" else p["weekly_system"]
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": json.dumps(inp, default=str)}]
        res = ollama.chat(msgs, model=model, temperature=0.2)
        text, stats = res["content"], {**stats, **res["stats"]}
        g = check_grounding(text, inp)
        reprompted = False
        if not g.ok:
            reprompted = True
            msgs += [
                {"role": "assistant", "content": text},
                {
                    "role": "user",
                    "content": f"These numbers are not in the input: {', '.join(g.violations)}. "
                    "Rewrite using only numbers from the input.",
                },
            ]
            text = ollama.chat(msgs, model=model, temperature=0.0)["content"]
        out = {"text": text, "reprompted": reprompted}
        cache.put(k, JOB, p["version"], model, out)
    g = check_grounding(out["text"], inp)
    return {
        "kind": kind,
        "voyage_id": voyage_id,
        "text": out["text"],
        "word_count": len(out["text"].split()),
        "grounding": {
            "ok": g.ok,
            "checked": g.checked,
            "violations": g.violations,
            "reprompted": out.get("reprompted", False),
        },
        "input": inp,
        "stats": stats,
        "prompt_version": p["version"],
        "model": model,
    }
