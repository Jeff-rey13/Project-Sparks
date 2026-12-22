"""Check Ollama, load the models into memory, and print measured speed.

Run with `make llm-setup` or `uv run python -m app.llm.warmup`.
"""

from __future__ import annotations

import sys

from app.llm.providers import ollama


def main() -> int:
    st = ollama.status()
    if not st["running"]:
        print(st["message"])
        return 1
    if not st["model_available"]:
        print(f"Model {ollama.LLM_MODEL} isn't pulled. Run `ollama pull {ollama.LLM_MODEL}`.")
        return 1
    print(f"Ollama is running. Chat model: {ollama.LLM_MODEL}. Embedding model: {ollama.EMBED_MODEL}.")
    try:
        ollama.chat([{"role": "user", "content": "Reply with OK."}], num_predict=8)  # cold load
        r = ollama.chat([{"role": "user", "content": "Count from 1 to 40, comma separated."}], num_predict=160)
        s = r["stats"]
        print(f"Chat warm: {s['output_tokens']} tokens in {s['wall_s']} s ({s['tokens_per_s']} tok/s).")
    except ollama.LLMUnavailable as exc:
        print(f"Chat failed: {exc}")
        return 1
    try:
        v = ollama.embed(["noon report"])[0]
        print(f"Embeddings OK ({len(v)} dimensions).")
    except Exception as exc:  # noqa: BLE001
        print(
            f"Embeddings unavailable ({exc}). Run `ollama pull {ollama.EMBED_MODEL}`; Ask Sparks falls back to keyword search."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
