"""L2: master's remark -> cause labels, affected hours, one-line reason."""

from __future__ import annotations

import json
from typing import Any

from app import db
from app.llm import cache, prompts
from app.llm.providers import ollama

JOB = "remarks"
LABELS = ["weather", "engine", "drifting", "slow_steaming", "passage", "none"]


def schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "labels": {"type": "array", "items": {"type": "string", "enum": LABELS}, "minItems": 1},
            "affected_hours": {"type": ["number", "null"]},
            "reason": {"type": "string"},
        },
        "required": ["labels", "affected_hours", "reason"],
    }


def build_messages(remark: str, version: str | None = None) -> list[dict[str, str]]:
    p = prompts.load(JOB, version)
    msgs = [{"role": "system", "content": p["system"]}]
    for ex in p.get("examples", []):
        msgs.append({"role": "user", "content": ex["remark"]})
        msgs.append({"role": "assistant", "content": json.dumps(ex["output"])})
    msgs.append({"role": "user", "content": remark or "Nil."})
    return msgs


def clean(raw: dict[str, Any]) -> dict[str, Any]:
    labels = [x for x in dict.fromkeys(raw.get("labels") or []) if x in LABELS] or ["none"]
    if len(labels) > 1 and "none" in labels:
        labels.remove("none")
    hrs = raw.get("affected_hours")
    try:
        hrs = None if hrs is None else max(0.0, min(25.0, float(hrs)))
    except (TypeError, ValueError):
        hrs = None
    return {"labels": labels, "affected_hours": hrs, "reason": str(raw.get("reason") or "").strip()[:200]}


def interpret(
    remark: str, *, model: str | None = None, version: str | None = None, use_cache: bool = True
) -> dict[str, Any]:
    p = prompts.load(JOB, version)
    model = model or ollama.LLM_MODEL
    k = cache.key(JOB, p["version"], model, remark)
    raw = cache.get(k) if use_cache else None
    stats: dict[str, Any] = {"cached": raw is not None}
    if raw is None:
        raw, s = ollama.chat_json(build_messages(remark, p["version"]), schema(), model=model, temperature=0.0)
        stats.update(s)
        cache.put(k, JOB, p["version"], model, raw)
    return {**clean(raw), "stats": stats, "prompt_version": p["version"], "model": model}


def store(report_id: int, res: dict[str, Any]) -> None:
    with db.cursor() as cur:
        cur.execute("DELETE FROM remark_labels WHERE report_id = ?", [report_id])
        cur.execute(
            "INSERT INTO remark_labels VALUES (?, ?, ?, ?)",
            [report_id, ";".join(res["labels"]), res["affected_hours"], res["reason"]],
        )
