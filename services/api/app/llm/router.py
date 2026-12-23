"""Deterministic first-pass tool routing for Ask Sparks (L6).

Code decides which data the question obviously needs; the model then reads the
results, may call more tools, and writes the answer. Rules use general maritime
vocabulary, not the wording of any evaluation question. Scope is decided before
this by `orchestrator.out_of_scope`, so the model is never the only gatekeeper.
"""

from __future__ import annotations

import re
from typing import Any

from app.realdata.clause import CHOSEN
from app.realdata.sea import SEA_AREAS

Call = tuple[str, dict[str, Any]]

DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
VOYAGE = re.compile(r"\bV(\d{1,2})\b", re.IGNORECASE)

RULES: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"\b(error|warning|duplicate|missing|invalid|impossible|validation|data quality|"
            r"wrong (in|with) the data|rob (problem|issue|mismatch|reconcil)|reconcil|typo|decimal)",
            re.I,
        ),
        "get_findings",
    ),
    (
        re.compile(
            r"\b(remark|master (said|says|report)|slow[- ]?steam|drift|engine (problem|trouble|issue|repair)|"
            r"breakdown|waiting|anchorage)",
            re.I,
        ),
        "get_remarks",
    ),
    (
        re.compile(r"\b(foul|hull|clean(ing|ed)?|more fuel than|excess fuel|over[- ]?consum|degrad|trend)", re.I),
        "get_performance_trend",
    ),
    (re.compile(r"\b(emission|co2|co₂|carbon|aer|cii)\b", re.I), "get_emissions"),
    (
        re.compile(
            r"\b(warrant|charter[- ]?party|clause|sop|procedure|glossary|defin|what (is|does|are) (an? )?"
            r"[a-z' ]{1,25}(mean|stand for)?\??$|meaning|must the master|reply to|deadline)",
            re.I,
        ),
        "search_docs",
    ),
    (re.compile(r"\b(which|what|list|how many) voyages\b|\bvoyages (has|have|did)\b", re.I), "list_voyages"),
]

SHIP = re.compile(r"\b(?i:ship)[- ]?([A-Z])\b")  # the letter must be a capital, as in SHIP-C
PASSAGE = re.compile(r"\bpassage\s+(\d{1,2})\b", re.IGNORECASE)
WHAT_IF = re.compile(r"\bwhat if\b|\bif (the )?(warrant|limit|clause|good weather)|\binstead\b|\bstricter\b", re.I)
REAL_SHIPS = re.compile(r"\breal ships?\b|\bais\b|\bcontainer ships\b", re.IGNORECASE)
REPORT_WORD = re.compile(r"\breport(ed|s)?\b|\bnoon\b", re.IGNORECASE)
WEATHER_WORD = re.compile(r"\b(weather|beaufort|wind|waves?|sea state)\b", re.IGNORECASE)
CHECK_WORD = re.compile(r"\b(right|correct|accurate|true|match|check|verify|plausible|real|wrong|overstat)", re.I)
SEA_NOW = re.compile(r"\b(weather|wind|waves?|sea state|conditions|current|forecast|beaufort|swell)\b", re.IGNORECASE)

# questions that are clearly about one day's numbers rather than a definition
DAY_WORDS = re.compile(r"\b(weather|fuel|speed|why|what happened|wind|sea|beaufort|high|low|excess)\b", re.I)


def what_if_terms(q: str) -> dict[str, Any]:
    """Changed Clause 29 terms named in a what-if question about a real ship."""
    out: dict[str, Any] = {}
    if m := re.search(r"(\d{1,2}(?:\.\d+)?)\s*(?:knots?|kn)\b", q, re.I):
        out["warranted_kn"] = float(m.group(1))
    if m := re.search(r"\b(?:beaufort|bf|force)\s*(\d{1,2})\b", q, re.I):
        out["max_beaufort"] = int(m.group(1))
    if m := re.search(r"(\d(?:\.\d+)?)\s*(?:m|metres?|meters?)\b", q, re.I):
        out["max_wave_m"] = float(m.group(1))
    if re.search(r"\bstraits?\b.*\b(break|end|count|stop)", q, re.I):
        out["straits_break_a_day"] = True
    return out


def route(question: str) -> list[Call]:
    q = question.strip()
    calls: list[Call] = []
    voyages = sorted({f"V{int(m):02d}" for m in VOYAGE.findall(q)})
    dates = DATE.findall(q)

    if dates and (DAY_WORDS.search(q) or len(q) < 60):
        calls.append(("explain_day", {"date": dates[0]}))
    if len(voyages) >= 2:
        calls.append(("compare_voyages", {"voyage_ids": voyages[:5]}))
    elif len(voyages) == 1:
        if re.search(r"warrant|charter|good weather|claim", q, re.I):
            calls.append(("good_weather_performance", {"voyage_id": voyages[0]}))
        else:
            calls.append(("get_voyage_summary", {"voyage_id": voyages[0]}))

    for pat, tool in RULES:
        if tool in {c[0] for c in calls} or not pat.search(q):
            continue
        if tool == "search_docs":
            calls.append((tool, {"query": q[:300]}))
        elif tool in ("get_findings", "get_remarks", "get_emissions") and len(voyages) == 1:
            calls.append((tool, {"voyage_id": voyages[0]}))
        else:
            calls.append((tool, {}))
    # real AIS ships, known by code only
    ships = sorted({f"SHIP-{m}" for m in SHIP.findall(q) if f"SHIP-{m}" in CHOSEN})
    passage = PASSAGE.search(q)
    if len(ships) == 1 and passage:
        calls.insert(0, ("explain_real_passage", {"ship": ships[0], "passage": int(passage.group(1))}))
    elif len(ships) == 1 and WHAT_IF.search(q) and what_if_terms(q):
        calls.insert(0, ("what_if_real", {"ship": ships[0], **what_if_terms(q)}))
    elif len(ships) == 1 and not WHAT_IF.search(q):
        calls.insert(0, ("get_real_ship_assessment", {"ship": ships[0]}))
    elif not ships and REAL_SHIPS.search(q):
        calls.insert(0, ("get_real_ships", {}))
    # was the weather in a noon report right?
    if dates and REPORT_WORD.search(q) and WEATHER_WORD.search(q) and CHECK_WORD.search(q):
        calls = [c for c in calls if c[0] != "explain_day"]
        calls.insert(0, ("check_report_weather", {"date": dates[0]}))
    # sea conditions at a named sea area; other places are left to the model
    area = next((a for a in SEA_AREAS if re.search(rf"\b{a}\b", q, re.I)), None)
    if area and SEA_NOW.search(q) and not ships:
        args: dict[str, Any] = {"place": area}
        if dates:
            args["day"] = dates[0]
        calls = [c for c in calls if c[0] != "explain_day"]
        calls.insert(0, ("sea_conditions", args))
    # fouling cost: money or "how much extra fuel", but only in a hull/fouling context
    if re.search(r"foul|hull|clean", q, re.I) and re.search(r"cost|usd|dollar|money|extra fuel|how much", q, re.I):
        calls.append(("get_fouling_cost", {}))
    return calls[:3]
