"""L7: claim memo for one real ship (D28).

Code decides the verdict, the evidence, the owners' likely objections and the uncertainties
(`app.realdata.facts.claim_input`); the model only writes them up. Four checks run on every memo: the
grounding guard (every number from the input), the verdict line copied exactly, the three sections present,
and every passage that must be discussed named. One re-prompt lists whatever failed.
"""

from __future__ import annotations

import json
import re
from typing import Any

from app.llm import cache, prompts
from app.llm.grounding import check_grounding
from app.llm.providers import ollama
from app.realdata import facts

JOB = "claim"
SECTIONS = ("Evidence", "Owners' likely objections", "Uncertainty")
CLAUSE_REFS = {
    "29": "speed and consumption warranty",
    "29.1": "good weather definition: Beaufort 4, 1.25 m, 24 continuous hours",
    "29.2": "meaning of about: 0.5 kn speed tolerance",
    "29.3": "excluded periods: slow steaming on orders, stoppages, straits, canals",
    "29.4": "evidence and claims",
}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("*", "").replace("#", "")).strip().rstrip(".").lower()


def _section(text: str, name: str) -> str:
    """Text under a heading, up to the next known heading."""
    lines = text.splitlines()
    out, inside = [], False
    for ln in lines:
        head = _norm(ln).rstrip(":")
        if head in {_norm(s) for s in SECTIONS}:
            inside = head == _norm(name)
            continue
        if inside:
            out.append(ln)
    return "\n".join(out)


def checks(text: str, inp: dict[str, Any]) -> dict[str, Any]:
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    heads = {_norm(ln).rstrip(":") for ln in text.splitlines()}
    missing_sections = [s for s in SECTIONS if _norm(s) not in heads]
    mentioned = {int(n) for n in re.findall(r"passage\s+(\d+)", text, re.IGNORECASE)}
    missing_passages = [p for p in inp["must_mention_passages"] if p not in mentioned]
    obj_text = _section(text, SECTIONS[1])
    objections = [ln for ln in obj_text.splitlines() if ln.strip().startswith(("-", "*", "•"))]
    allowed = max(1, len(inp["owners_points"]))
    in_objections = {int(n) for n in re.findall(r"passage\s+(\d+)", obj_text, re.IGNORECASE)}
    missing_objections = sorted({o["passage"] for o in inp["owners_points"]} - in_objections)
    # a passage left out for slow steaming must be described as such, not as a weather problem
    slow = [x["passage"] for x in inp["passages_not_assessed"] if "slow steaming" in x["reason"]]
    lines = text.splitlines()
    wrong_reason = [
        n
        for n in slow
        if not any("slow" in ln.lower() for ln in lines if re.search(rf"passage\s+{n}\b", ln, re.IGNORECASE))
    ]
    # every passage named must exist, and each assessed passage's speed must sit on its own line
    known = {p["passage"] for p in inp["assessed_passages"]} | {x["passage"] for x in inp["passages_not_assessed"]}
    invented = sorted(mentioned - known)
    misattributed = []
    for p in inp["assessed_passages"]:
        own = [ln for ln in lines if re.search(rf"passage\s+{p['passage']}\b", ln, re.IGNORECASE)]
        nums = {float(x) for ln in own for x in re.findall(r"\d+(?:\.\d+)?", ln)}
        if p["good_weather_speed_kn"] is not None and round(float(p["good_weather_speed_kn"]), 2) not in nums:
            misattributed.append(p["passage"])
    g = check_grounding(text, inp)
    out = {
        "verdict_line": _norm(first) == _norm(inp["verdict_line"]),
        "sections": not missing_sections,
        "passages": not missing_passages,
        "objections_from_data": len(objections) <= allowed and not missing_objections,
        "reasons_correct": not wrong_reason,
        "passages_real": not invented and not misattributed,
        "grounding": g.ok,
    }
    return {
        **out,
        "all_ok": all(out.values()),
        "missing_sections": missing_sections,
        "missing_passages": missing_passages,
        "objection_bullets": len(objections),
        "objections_allowed": allowed,
        "missing_objections": missing_objections,
        "wrong_reason_passages": wrong_reason,
        "invented_passages": invented,
        "misattributed_passages": misattributed,
        "violations": g.violations,
    }


def _repair_note(c: dict[str, Any], inp: dict[str, Any]) -> str:
    notes = []
    if not c["verdict_line"]:
        notes.append(f'The first line must be exactly: "{inp["verdict_line"]}"')
    if c["missing_sections"]:
        notes.append(f"Add these section headings on their own lines: {', '.join(c['missing_sections'])}.")
    if c["missing_passages"]:
        notes.append(f"Name these passages: {', '.join(f'passage {p}' for p in c['missing_passages'])}.")
    if not c["objections_from_data"]:
        missing = ", ".join(f"passage {p}" for p in c["missing_objections"])
        notes.append(
            "Owners' likely objections must have one bullet per item in owners_points, naming its passage"
            + (f"; missing: {missing}." if missing else ".")
        )
    if c["wrong_reason_passages"]:
        listed = ", ".join(f"passage {p}" for p in c["wrong_reason_passages"])
        notes.append(
            "These passages were not assessed because their speed suggests slow steaming on orders "
            f"(Clause 29.3), not because of the weather; say so: {listed}."
        )
    if c["invented_passages"]:
        listed = ", ".join(f"passage {p}" for p in c["invented_passages"])
        notes.append(f"These passages do not exist; use only the passage numbers in the input: {listed}.")
    if c["misattributed_passages"]:
        listed = ", ".join(f"passage {p}" for p in c["misattributed_passages"])
        notes.append(f"Give each assessed passage its own good_weather_speed_kn on its own line: {listed}.")
    if c["violations"]:
        notes.append(f"These numbers are not in the input: {', '.join(c['violations'])}. Use only input numbers.")
    return " ".join(notes) + " Rewrite the whole memo."


def memo_from_input(
    inp: dict[str, Any], *, model: str | None = None, version: str | None = None, use_cache: bool = True
) -> dict[str, Any]:
    p = prompts.load(JOB, version)
    model = model or ollama.LLM_MODEL
    payload = {**inp, "clause_references": CLAUSE_REFS}
    k = cache.key(JOB, p["version"], model, payload)
    out = cache.get(k) if use_cache else None
    stats: dict[str, Any] = {"cached": out is not None}
    if out is None:
        msgs = [{"role": "system", "content": p["system"]}, {"role": "user", "content": json.dumps(payload)}]
        res = ollama.chat(msgs, model=model, temperature=0.1)
        text, stats = res["content"], {**stats, **res["stats"]}
        c = checks(text, payload)
        reprompted = False
        if not c["all_ok"]:
            reprompted = True
            msgs += [{"role": "assistant", "content": text}, {"role": "user", "content": _repair_note(c, payload)}]
            text = ollama.chat(msgs, model=model, temperature=0.0)["content"]
        out = {"text": text, "reprompted": reprompted}
        cache.put(k, JOB, p["version"], model, out)
    c = checks(out["text"], payload)
    return {
        "text": out["text"],
        "checks": c,
        "reprompted": out.get("reprompted", False),
        "word_count": len(out["text"].split()),
        "input": payload,
        "stats": stats,
        "prompt_version": p["version"],
        "model": model,
    }


def memo(ship: str, **kw: Any) -> dict[str, Any]:
    inp = facts.claim_input(ship)
    if "error" in inp:
        return {"error": inp["error"]}
    return {"ship": inp["ship"], **memo_from_input(inp, **kw)}
