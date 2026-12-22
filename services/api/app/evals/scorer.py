"""Scoring functions for each LLM job."""

from __future__ import annotations

import re
from typing import Any

from app.llm.grounding import numbers_in_text

LABELS = ["weather", "engine", "drifting", "slow_steaming", "passage", "none"]


def num_equal(a: Any, b: Any, tol: float = 0.011) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    try:
        return abs(float(a) - float(b)) <= tol
    except (TypeError, ValueError):
        return str(a).strip().lower() == str(b).strip().lower()


def macro_f1(pairs: list[tuple[list[str], list[str]]]) -> dict[str, Any]:
    per: dict[str, dict[str, float]] = {}
    for lab in LABELS:
        tp = sum(1 for t, p in pairs if lab in t and lab in p)
        fp = sum(1 for t, p in pairs if lab not in t and lab in p)
        fn = sum(1 for t, p in pairs if lab in t and lab not in p)
        if tp + fn == 0:
            continue
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn)
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        per[lab] = {"precision": round(prec, 3), "recall": round(rec, 3), "f1": round(f1, 3), "support": tp + fn}
    macro = sum(v["f1"] for v in per.values()) / len(per) if per else 0.0
    return {"macro_f1": round(macro, 3), "per_label": per}


def number_in_text(expected: float, text: str) -> bool:
    """Expected number appears in text, allowing the precision the writer used."""
    for v, tok, *_ in numbers_in_text(text):
        dec = len(tok.split(".", 1)[1]) if "." in tok else 0
        tol = 0.5 * 10 ** (-dec) + 1e-9
        for e in (expected, abs(expected), expected / 1000):
            if abs(abs(v) - abs(e)) <= tol or (e and abs(abs(v) - abs(e)) / abs(e) <= 0.006):
                return True
    return False


RULE_WORDS = {
    "V-001": ["speed", "knot", " kn"],
    "V-002": ["fuel", "consumption", "decimal", "speed", "range"],
    "V-003": ["missing", "not included", "not reported", "omitted", "provide", "blank"],
    "V-004": ["zero", "negative", "distance", "hours", "fuel"],
    "V-005": ["duplicate", "second report", "two reports", "already", "twice", "repeated"],
    "V-006": ["rob", "remaining on board", "reconcil"],
}


def finding_covered(body: str, finding: dict[str, Any]) -> bool:
    low = body.lower()
    words = RULE_WORDS.get(finding["rule_id"], [])
    if any(w in low for w in words):
        return True
    vals = [v for v in (finding.get("values") or {}).values() if isinstance(v, (int, float))]
    return any(number_in_text(float(v), body) for v in vals)


def word_count(text: str) -> int:
    return len(re.findall(r"\S+", text))
