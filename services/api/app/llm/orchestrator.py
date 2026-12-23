"""Tool-calling loop with streaming events and guardrails (used by L6 and L4).

Events (all dicts with a "type"):
  status       {"text"}                     plain-words progress ("Checking voyage summary…")
  tool_call    {"name", "args", "label"}
  tool_result  {"name", "result"}
  citation     {"doc", "section"}
  token        {"text"}
  replace      {"text"}                     final text after a grounding re-prompt
  final        {"text", "grounding", "tools_used", "stats", "check_note"}
  error        {"message"}
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any

from app.llm import tools as T
from app.llm.grounding import check_grounding
from app.llm.providers import ollama

REFUSAL = "I can only answer from this ship's data and the loaded documents."
CLAIM_NOTE = "Check before using: a real performance claim also needs independent weather data."
MAX_RESULT_CHARS = 2500

IN_SCOPE = re.compile(
    r"ship|vessel|voyage|\bv\d{1,2}\b|fuel|consum|speed|knot|emission|co2|carbon|cii|aer|fouling|hull|clean|"
    r"weather|beaufort|\bbf\b|storm|remark|engine|data|error|warning|report|rob|bunker|charter|warrant|claim|"
    r"perform|cost|\bdays?\b|anomal|drift|slow|port|route|laden|ballast|draft|rpm|load|mape|model|sop|glossary|"
    r"clause|document|query|excess|expected|noon|month|week|summar|trend|sea|wind|swell|why|how much|"
    r"\bais\b|wave|\bcurrents\b|(ocean|sea|tidal) current|forecast|tide|belt|kattegat|skagerrak|baltic|north sea|channel|strait|harbou?r|"
    r"\d{4}-\d{2}-\d{2}|june|july|august|september|october|november",
    re.IGNORECASE,
)


def out_of_scope(question: str) -> bool:
    return IN_SCOPE.search(question) is None


def _compact(result: dict[str, Any]) -> str:
    s = json.dumps(result, default=str)
    return s if len(s) <= MAX_RESULT_CHARS else s[:MAX_RESULT_CHARS] + '…"}'


def _parse_args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            v = json.loads(raw)
            return v if isinstance(v, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def run_tools_loop(
    messages: list[dict[str, Any]],
    tool_names: list[str],
    *,
    max_rounds: int = 4,
    model: str | None = None,
    temperature: float = 0.2,
    think: bool = False,
    final_stream: bool = True,
    pre_calls: list[tuple[str, dict[str, Any]]] | None = None,
) -> Iterator[dict[str, Any]]:
    """Run tool rounds, then yield the final answer. The final message text is
    accumulated from `token` events; the caller applies grounding.

    pre_calls: tools chosen by code (router.route) and run before the model's first turn.
    The model can still call more tools; with no route, it decides alone (and may refuse)."""
    schemas = T.schemas(tool_names)
    used: list[dict[str, Any]] = []
    repairs = 0
    if pre_calls:
        routed = [(n, a) for n, a in pre_calls if n in tool_names]
        if routed:
            messages.append(
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"function": {"name": n, "arguments": a}} for n, a in routed],
                }
            )
            for name, args in routed:
                yield {"type": "tool_call", "name": name, "args": args, "label": T.plain_label(name)}
                yield {"type": "status", "text": f"{T.plain_label(name)}…"}
                result = T.run(name, args)
                used.append({"name": name, "args": args, "result": result})
                yield {"type": "tool_result", "name": name, "result": result}
                if name == "search_docs":
                    for p in result.get("passages", []):
                        yield {"type": "citation", "doc": p["doc"], "section": p["section"]}
                messages.append({"role": "tool", "content": _compact(result), "tool_name": name})
    for rnd in range(max_rounds + 1):
        allow_tools = rnd < max_rounds
        text = ""
        calls: list[dict[str, Any]] = []
        stats: dict[str, Any] = {}
        for ev in ollama.chat_stream(
            messages, model=model, temperature=temperature, think=think, tools=schemas if allow_tools else None
        ):
            if "tool_calls" in ev:
                calls += ev["tool_calls"]
            elif "token" in ev:
                text += ev["token"]
                if not calls and final_stream:
                    yield {"type": "token", "text": ev["token"]}
            elif ev.get("done"):
                stats = ev["stats"]
        if not calls:
            yield {"type": "_final_raw", "text": ollama.strip_thinking(text), "tools_used": used, "stats": stats}
            return
        messages.append({"role": "assistant", "content": "", "tool_calls": calls})
        for c in calls:
            fn = c.get("function", {})
            name = fn.get("name", "")
            args = _parse_args(fn.get("arguments"))
            yield {"type": "tool_call", "name": name, "args": args, "label": T.plain_label(name)}
            yield {"type": "status", "text": f"{T.plain_label(name)}…"}
            result = T.run(name, args)
            if "error" in result and repairs < 2:
                repairs += 1
            used.append({"name": name, "args": args, "result": result})
            yield {"type": "tool_result", "name": name, "result": result}
            if name == "search_docs":
                for p in result.get("passages", []):
                    yield {"type": "citation", "doc": p["doc"], "section": p["section"]}
            messages.append({"role": "tool", "content": _compact(result), "tool_name": name})
    yield {"type": "_final_raw", "text": "", "tools_used": used, "stats": {}}


def ground_and_finish(
    text: str,
    used: list[dict[str, Any]],
    messages: list[dict[str, Any]],
    extra_sources: Any = None,
    model: str | None = None,
) -> Iterator[dict[str, Any]]:
    """Apply the grounding guard (re-prompt once) and emit the final event."""
    sources = [u["result"] for u in used] + ([extra_sources] if extra_sources is not None else [])
    g = check_grounding(text, sources)
    reprompted = False
    if not g.ok and text:
        reprompted = True
        fix = messages + [
            {"role": "assistant", "content": text},
            {
                "role": "user",
                "content": (
                    f"These numbers are not in the tool results: {', '.join(g.violations)}. Rewrite the answer "
                    "using only numbers that appear in the tool results. Keep it short."
                ),
            },
        ]
        res = ollama.chat(fix, model=model, temperature=0.0)
        new = res["content"]
        g2 = check_grounding(new, sources)
        if g2.ok or len(g2.violations) < len(g.violations):
            text, g = new, g2
            yield {"type": "replace", "text": text}
    check_note = None
    names = {u["name"] for u in used}
    if "good_weather_performance" in names or "warrant" in text.lower():
        check_note = CLAIM_NOTE
        text = text.replace(CLAIM_NOTE, "").strip()
    yield {
        "type": "final",
        "text": text,
        "check_note": check_note,
        "grounding": {"ok": g.ok, "checked": g.checked, "violations": g.violations, "reprompted": reprompted},
        "tools_used": [u["name"] for u in used],
    }
