"""Grounding guard and source-span check.

Grounding guard: every number in generated text must match a number from the
input or tool results (allowing rounding, t/kt and fraction/percent changes), or
an allowlist (dates, IDs, small list ordinals). Violations are returned so the
caller can re-prompt once and then show a warning badge.

Source-span check (L1): every extracted number must appear in the email text,
allowing format differences (28.4 vs 28.40, 312 vs 312.0, decimal vs deg-min).
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

# numbers not glued to letters on the left (so "V03", "L1", "qwen3" are ignored)
NUM_RE = re.compile(r"(?<![A-Za-z0-9_.\-])[-−]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![A-Za-z0-9_.\-])[-−]?\d+(?:\.\d+)?")
DATE_RE = re.compile(
    # dotted dates only with a year (14.05.26), so decimals like 13.63 are never masked
    r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b|\b\d{1,2}\.\d{1,2}\.\d{2,4}\b|"
    r"\b\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?(?:\s+\d{4})?\b|"
    r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{4})?\b",
    re.IGNORECASE,
)
ID_RE = re.compile(r"\b(?:V|L|E-?|V-)\d+\b|\b[A-Z]{1,3}-\d{2,4}\b")
TIME_RE = re.compile(r"\b\d{4}\s?(?:LT|UTC|hrs?)\b|\b\d{1,2}:\d{2}\b")


def parse_number(tok: str) -> float:
    return float(tok.replace(",", "").replace("−", "-"))


def numbers_in_text(text: str) -> list[tuple[float, str, int, int]]:
    """Numbers in free text, skipping dates, IDs and clock times. Returns (value, token, start, end)."""
    masked = text
    for rx in (DATE_RE, ID_RE, TIME_RE):
        masked = rx.sub(lambda m: " " * len(m.group(0)), masked)
    out = []
    for m in NUM_RE.finditer(masked):
        tok = m.group(0)
        try:
            out.append((parse_number(tok), tok, m.start(), m.end()))
        except ValueError:
            continue
    return out


def collect_numbers(obj: Any) -> set[float]:
    """All numbers in a nested JSON-like object, including numbers inside strings."""
    found: set[float] = set()

    def walk(o: Any) -> None:
        if isinstance(o, bool) or o is None:
            return
        if isinstance(o, (int, float)):
            if math.isfinite(float(o)):
                found.add(float(o))
        elif isinstance(o, str):
            for v, *_ in numbers_in_text(o):
                found.add(v)
        elif isinstance(o, dict):
            for k, v in o.items():
                walk(v)
                if isinstance(k, str):
                    walk(k)
        elif isinstance(o, (list, tuple, set)):
            for v in o:
                walk(v)

    walk(obj)
    return found


def _variants(v: float) -> list[float]:
    """A source number in the forms a writer might legitimately use."""
    out = [v, abs(v)]
    out += [v / 1000, v * 1000]  # t <-> kt
    out += [v * 100, v / 100]  # fraction <-> percent
    return out


def _matches(x: float, decimals: int, sources: Iterable[float]) -> bool:
    """x was written with `decimals` decimals, so any source within half a unit of
    that precision matches (312 matches 311.6; 28.4 matches 28.43). Values within
    0.5% also match (e.g. 187k for 187,320)."""
    x = abs(x)
    tol = 0.5 * 10 ** (-decimals) + 1e-9
    for s in sources:
        for c in _variants(s):
            c = abs(c)
            if abs(c - x) <= tol or (c > 0 and abs(c - x) / c <= 0.005):
                return True
    return False


def _decimals(tok: str) -> int:
    return len(tok.split(".", 1)[1]) if "." in tok else 0


@dataclass
class GroundingResult:
    ok: bool
    checked: int
    violations: list[str] = field(default_factory=list)


ALLOWED_SMALL = {0.0, 1.0, 2.0, 3.0}


def check_grounding(text: str, sources: Any, extra_allowed: Iterable[float] = ()) -> GroundingResult:
    src = collect_numbers(sources) | set(extra_allowed)
    nums = numbers_in_text(text)
    bad = []
    for v, tok, *_ in nums:
        if v in ALLOWED_SMALL:
            continue
        if 1900 <= v <= 2100 and float(v).is_integer():  # years
            continue
        if not _matches(v, _decimals(tok), src):
            bad.append(tok)
    return GroundingResult(ok=not bad, checked=len(nums), violations=bad)


# ---------------------------------------------------------------- source spans (L1)


def _degmin_forms(v: float) -> list[str]:
    a = abs(v)
    deg = int(a)
    mins = (a - deg) * 60
    forms = []
    for m in (f"{mins:04.1f}", f"{mins:.1f}", f"{round(mins):02d}"):
        for d in (f"{deg:02d}", f"{deg:03d}", f"{deg}"):
            forms += [f"{d}-{m}", f"{d}°{m}", f"{d} {m}", f"{d}{m}"]
    return forms


def number_forms(v: float) -> list[str]:
    forms = {f"{v:g}", f"{v:.0f}", f"{v:.1f}", f"{v:.2f}"}
    if float(v).is_integer():
        forms.add(str(int(v)))
    return sorted(forms, key=len, reverse=True)


def find_span(text: str, value: Any, kind: str = "number") -> tuple[int, int] | None:
    """Locate `value` in `text`. kind: number | lat | lon | text."""
    if value is None:
        return None
    if kind == "text":
        s = str(value).strip()
        if not s:
            return None
        i = text.lower().find(s.lower()[:40])
        return (i, i + min(len(s), 40)) if i >= 0 else None
    v = float(value)
    candidates = number_forms(abs(v)) if kind == "number" else number_forms(abs(v)) + _degmin_forms(v)
    if kind == "number" and v < 0:
        candidates = number_forms(v) + candidates
    for c in candidates:
        for m in re.finditer(re.escape(c), text):
            a, b = m.start(), m.end()
            before = text[a - 1] if a > 0 else " "
            after = text[b] if b < len(text) else " "
            if before.isdigit() or after.isdigit() or (after == "." and b + 1 < len(text) and text[b + 1].isdigit()):
                continue
            if before == "." and a >= 2 and text[a - 2].isdigit():
                continue
            return (a, b)
    return None
