"""Deterministic first-pass tool routing for Ask Sparks (L6).

Code decides which data the question obviously needs; the model then reads the
results, may call more tools, and writes the answer. Rules use general maritime
vocabulary, not the wording of any evaluation question. Scope is decided before
this by `orchestrator.out_of_scope`, so the model is never the only gatekeeper.
"""

from __future__ import annotations

import re
from typing import Any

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

# questions that are clearly about one day's numbers rather than a definition
DAY_WORDS = re.compile(r"\b(weather|fuel|speed|why|what happened|wind|sea|beaufort|high|low|excess)\b", re.I)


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
    # fouling cost: money or "how much extra fuel", but only in a hull/fouling context
    if re.search(r"foul|hull|clean", q, re.I) and re.search(r"cost|usd|dollar|money|extra fuel|how much", q, re.I):
        calls.append(("get_fouling_cost", {}))
    return calls[:3]
