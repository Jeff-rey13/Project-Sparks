"""Ollama provider: chat (with JSON-schema format and tools), streaming, embeddings.

qwen3 sometimes emits reasoning text and a </think> tag even with think=false, so
every response passes through strip_thinking() before use.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Iterator
from typing import Any

import httpx

OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
LLM_MODEL = os.environ.get("LLM_MODEL", "qwen3:4b-instruct")
LLM_MODEL_LIGHT = os.environ.get("LLM_MODEL_LIGHT", "qwen3:1.7b")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "nomic-embed-text")
NUM_CTX = int(os.environ.get("LLM_NUM_CTX", "4096"))
TIMEOUT = httpx.Timeout(180.0, connect=3.0)

NOT_RUNNING = "The local model isn't running. Start Ollama, then run `ollama pull qwen3:4b`."

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


class LLMUnavailable(RuntimeError):
    pass


def strip_thinking(text: str) -> str:
    """Remove <think>...</think> blocks, and anything before a stray </think>."""
    text = _THINK_RE.sub("", text)
    if "</think>" in text:
        text = text.split("</think>", 1)[1]
    return text.strip()


def status() -> dict[str, Any]:
    if os.environ.get("NOONGUARD_FAKE_LLM") == "1":
        return {"running": True, "model": "fake", "model_available": True, "models": ["fake"], "embed_model": "fake"}
    try:
        r = httpx.get(f"{OLLAMA_HOST}/api/tags", timeout=2.0)
        r.raise_for_status()
        names = [m["name"] for m in r.json().get("models", [])]
        return {
            "running": True,
            "model": LLM_MODEL,
            "model_available": any(n.startswith(LLM_MODEL) for n in names),
            "models": names,
            "embed_model": EMBED_MODEL,
        }
    except (httpx.HTTPError, ValueError):
        return {"running": False, "model": LLM_MODEL, "message": NOT_RUNNING}


def chat(
    messages: list[dict[str, Any]],
    *,
    model: str | None = None,
    fmt: dict[str, Any] | None = None,
    tools: list[dict[str, Any]] | None = None,
    temperature: float = 0.0,
    think: bool = False,
    num_predict: int | None = None,
) -> dict[str, Any]:
    """Non-streaming chat. Returns {content, tool_calls, stats}."""
    body: dict[str, Any] = {
        "model": model or LLM_MODEL,
        "messages": messages,
        "stream": False,
        "think": think,
        "options": {"temperature": temperature, "num_ctx": NUM_CTX, "seed": 0},
        "keep_alive": "10m",
    }
    if num_predict:
        body["options"]["num_predict"] = num_predict
    if fmt is not None:
        body["format"] = fmt
    if tools:
        body["tools"] = tools
    t0 = time.perf_counter()
    try:
        r = httpx.post(f"{OLLAMA_HOST}/api/chat", json=body, timeout=TIMEOUT)
        r.raise_for_status()
    except httpx.ConnectError as exc:
        raise LLMUnavailable(NOT_RUNNING) from exc
    except httpx.HTTPStatusError as exc:
        raise LLMUnavailable(f"Ollama returned an error: {exc.response.text[:200]}") from exc
    data = r.json()
    msg = data.get("message", {})
    return {
        "content": strip_thinking(msg.get("content", "") or ""),
        "tool_calls": msg.get("tool_calls") or [],
        "stats": _stats(data, time.perf_counter() - t0),
    }


def chat_json(
    messages: list[dict[str, Any]], schema: dict[str, Any], **kw: Any
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Structured output: returns (parsed JSON, stats). Raises ValueError if unparseable."""
    res = chat(messages, fmt=schema, **kw)
    text = res["content"]
    try:
        return json.loads(text), res["stats"]
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            return json.loads(m.group(0)), res["stats"]
        raise ValueError(f"Model output was not valid JSON: {text[:200]}") from None


FAKE = os.environ.get("NOONGUARD_FAKE_LLM") == "1"  # CI only: recorded, deterministic responses
_FAKE_STATS = {
    "model": "fake",
    "prompt_tokens": 0,
    "output_tokens": 0,
    "tokens_per_s": None,
    "wall_s": 0.0,
    "time_to_first_token_s": 0.0,
}


def _fake_stream(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None) -> Iterator[dict[str, Any]]:
    used_tool = any(m.get("role") == "tool" for m in messages)
    if tools and not used_tool:
        yield {"tool_calls": [{"function": {"name": "get_voyage_summary", "arguments": {"voyage_id": "V01"}}}]}
    else:
        for tok in ["The voyage ", "summary is shown ", "in the tool results."]:
            yield {"token": tok}
    yield {"done": True, "stats": dict(_FAKE_STATS)}


def chat_stream(
    messages: list[dict[str, Any]],
    *,
    model: str | None = None,
    temperature: float = 0.2,
    think: bool = False,
    tools: list[dict[str, Any]] | None = None,
) -> Iterator[dict[str, Any]]:
    """Stream tokens. Yields {"token": str}, {"tool_calls": [...]} and finally {"done": True, "stats": ...}."""
    if FAKE:
        yield from _fake_stream(messages, tools)
        return
    body: dict[str, Any] = {
        "model": model or LLM_MODEL,
        "messages": messages,
        "stream": True,
        "think": think,
        "options": {"temperature": temperature, "num_ctx": NUM_CTX, "seed": 0},
        "keep_alive": "10m",
    }
    if tools:
        body["tools"] = tools
    t0 = time.perf_counter()
    first: float | None = None
    in_think = False
    try:
        with httpx.stream("POST", f"{OLLAMA_HOST}/api/chat", json=body, timeout=TIMEOUT) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if not line:
                    continue
                data = json.loads(line)
                if data.get("message", {}).get("tool_calls"):
                    yield {"tool_calls": data["message"]["tool_calls"]}
                tok = data.get("message", {}).get("content", "")
                if tok:
                    if "<think>" in tok:
                        in_think = True
                    if in_think:
                        if "</think>" in tok:
                            in_think = False
                            tok = tok.split("</think>", 1)[1]
                        else:
                            continue
                    if tok:
                        if first is None:
                            first = time.perf_counter() - t0
                        yield {"token": tok}
                if data.get("done"):
                    stats = _stats(data, time.perf_counter() - t0)
                    stats["time_to_first_token_s"] = round(first or 0.0, 2)
                    yield {"done": True, "stats": stats}
    except httpx.ConnectError as exc:
        raise LLMUnavailable(NOT_RUNNING) from exc


def embed(texts: list[str]) -> list[list[float]]:
    try:
        r = httpx.post(f"{OLLAMA_HOST}/api/embed", json={"model": EMBED_MODEL, "input": texts}, timeout=TIMEOUT)
        r.raise_for_status()
    except httpx.ConnectError as exc:
        raise LLMUnavailable(NOT_RUNNING) from exc
    out: list[list[float]] = r.json()["embeddings"]
    return out


def _stats(data: dict[str, Any], wall: float) -> dict[str, Any]:
    ev, dur = data.get("eval_count", 0), data.get("eval_duration", 0)
    return {
        "model": data.get("model"),
        "prompt_tokens": data.get("prompt_eval_count", 0),
        "output_tokens": ev,
        "tokens_per_s": round(ev / (dur / 1e9), 1) if dur else None,
        "wall_s": round(wall, 2),
    }
