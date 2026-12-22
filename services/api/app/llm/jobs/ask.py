"""L6: Ask Sparks. Streams events for the assistant UI (see orchestrator)."""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

from app.llm import prompts
from app.llm import tools as T
from app.llm.orchestrator import REFUSAL, ground_and_finish, out_of_scope, run_tools_loop
from app.llm.providers import ollama
from app.llm.router import route

JOB = "ask"


def ask(
    question: str,
    history: list[dict[str, str]] | None = None,
    context: dict[str, Any] | None = None,
    *,
    model: str | None = None,
    version: str | None = None,
) -> Iterator[dict[str, Any]]:
    t0 = time.perf_counter()
    if out_of_scope(question):
        yield {"type": "token", "text": REFUSAL}
        yield {
            "type": "final",
            "text": REFUSAL,
            "check_note": None,
            "refused": True,
            "grounding": {"ok": True, "checked": 0, "violations": [], "reprompted": False},
            "tools_used": [],
        }
        return
    p = prompts.load(JOB, version)
    system = p["system"]
    if context:
        ctx = ", ".join(f"{k}: {v}" for k, v in context.items() if v)
        if ctx:
            system += f"\nThe user is looking at: {ctx}."
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for h in (history or [])[-4:]:
        if h.get("role") in ("user", "assistant") and h.get("content"):
            messages.append({"role": h["role"], "content": h["content"][:800]})
    messages.append({"role": "user", "content": question})
    yield {"type": "status", "text": "Reading the question…"}
    try:
        final: dict[str, Any] = {}
        for ev in run_tools_loop(messages, T.ASK_TOOLS, model=model, temperature=0.2, pre_calls=route(question)):
            if ev["type"] == "_final_raw":
                final = ev
            else:
                yield ev
        for ev in ground_and_finish(final.get("text", ""), final.get("tools_used", []), messages, model=model):
            if ev["type"] == "final":
                ev["stats"] = {
                    **final.get("stats", {}),
                    "total_s": round(time.perf_counter() - t0, 1),
                    "prompt_version": p["version"],
                    "model": model or ollama.LLM_MODEL,
                }
            yield ev
    except ollama.LLMUnavailable as exc:
        yield {"type": "error", "message": str(exc)}
