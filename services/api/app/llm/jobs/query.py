"""L3: draft a clarification email to the ship for a report's findings.

Input is only the report row and its findings. The grounding guard checks every
number; the app never sends email (the user edits and copies the draft).
"""

from __future__ import annotations

import json
from typing import Any

from app.llm import cache, prompts
from app.llm.grounding import check_grounding
from app.llm.providers import ollama

JOB = "query"
REPORT_FIELDS = [
    "report_date",
    "voyage_id",
    "distance_nm",
    "steaming_hours",
    "speed_kn",
    "me_fuel_t",
    "ae_fuel_t",
    "rob_t",
    "bunkers_received_t",
    "beaufort",
]
SCHEMA = {
    "type": "object",
    "properties": {"subject": {"type": "string"}, "body": {"type": "string"}},
    "required": ["subject", "body"],
}


def build_input(report: dict[str, Any], findings: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "report": {k: report.get(k) for k in REPORT_FIELDS if report.get(k) is not None},
        "findings": [{"rule": f["rule_id"], "severity": f["severity"], "message": f["message"]} for f in findings],
    }


def draft(
    report: dict[str, Any],
    findings: list[dict[str, Any]],
    *,
    model: str | None = None,
    version: str | None = None,
    use_cache: bool = True,
) -> dict[str, Any]:
    p = prompts.load(JOB, version)
    model = model or ollama.LLM_MODEL
    inp = build_input(report, findings)
    k = cache.key(JOB, p["version"], model, inp)
    out = cache.get(k) if use_cache else None
    stats: dict[str, Any] = {"cached": out is not None}
    if out is None:
        ex = p["example"]
        msgs = [
            {"role": "system", "content": p["system"]},
            {"role": "user", "content": json.dumps(ex["input"])},
            {"role": "assistant", "content": json.dumps(ex["output"])},
            {"role": "user", "content": json.dumps(inp, default=str)},
        ]
        out, s = ollama.chat_json(msgs, SCHEMA, model=model, temperature=0.2)
        stats.update(s)
        g = check_grounding(out["subject"] + "\n" + out["body"], inp)
        if not g.ok:
            msgs += [
                {"role": "assistant", "content": json.dumps(out)},
                {
                    "role": "user",
                    "content": f"These numbers are not in the input: {', '.join(g.violations)}. "
                    "Rewrite using only numbers from the input.",
                },
            ]
            out, _ = ollama.chat_json(msgs, SCHEMA, model=model, temperature=0.0)
            out["reprompted"] = True
        cache.put(k, JOB, p["version"], model, out)
    g = check_grounding(out["subject"] + "\n" + out["body"], inp)
    words = len(out["body"].split())
    return {
        "subject": out["subject"],
        "body": out["body"],
        "word_count": words,
        "grounding": {
            "ok": g.ok,
            "checked": g.checked,
            "violations": g.violations,
            "reprompted": bool(out.get("reprompted")),
        },
        "input": inp,
        "stats": stats,
        "prompt_version": p["version"],
        "model": model,
    }
