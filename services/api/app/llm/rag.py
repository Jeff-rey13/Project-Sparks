"""Retrieval over docs/knowledge: chunk by section, embed with nomic-embed-text,
store vectors in DuckDB, cosine search. A few hundred chunks need no vector DB."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from app import db
from app.llm.providers import ollama

KNOWLEDGE = Path(__file__).resolve().parents[4] / "docs" / "knowledge"


def chunks() -> list[dict[str, str]]:
    out = []
    for path in sorted(KNOWLEDGE.glob("*.md")):
        text = re.sub(r"```yaml.*?```", "", path.read_text(encoding="utf-8"), flags=re.DOTALL)
        title = path.stem.replace("_", " ")
        for sec in re.split(r"^## ", text, flags=re.MULTILINE)[1:]:
            head, _, body = sec.partition("\n")
            body = " ".join(body.split())
            if body:
                out.append({"doc_name": title, "section": head.strip(), "text": body})
    return out


def build_index(force: bool = False) -> int:
    with db.cursor() as cur:
        n = (cur.execute("SELECT count(*) FROM doc_chunks").fetchone() or (0,))[0]
    if n and not force:
        return int(n)
    cs = chunks()
    vecs = ollama.embed([f"search_document: {c['section']}. {c['text']}" for c in cs])
    with db.cursor() as cur:
        cur.execute("DELETE FROM doc_chunks")
        cur.executemany(
            "INSERT INTO doc_chunks VALUES (?, ?, ?, ?, ?)",
            [(i, c["doc_name"], c["section"], c["text"], v) for i, (c, v) in enumerate(zip(cs, vecs, strict=True))],
        )
    return len(cs)


def search(query: str, k: int = 3) -> list[dict[str, Any]]:
    build_index()
    with db.cursor() as cur:
        rows = cur.execute("SELECT doc_name, section, text, embedding FROM doc_chunks").fetchall()
    q = np.array(ollama.embed([f"search_query: {query}"])[0])
    m = np.array([r[3] for r in rows])
    sims = m @ q / (np.linalg.norm(m, axis=1) * np.linalg.norm(q) + 1e-9)
    top = np.argsort(-sims)[:k]
    return [
        {"doc": rows[i][0], "section": rows[i][1], "text": rows[i][2], "score": round(float(sims[i]), 3)} for i in top
    ]


@lru_cache(maxsize=1)
def warranty() -> dict[str, Any]:
    """Structured warranty figures from the sample charter-party clause."""
    text = (KNOWLEDGE / "charter_party_performance_clause.md").read_text(encoding="utf-8")
    m = re.search(r"```yaml(.*?)```", text, re.DOTALL)
    data: dict[str, Any] = yaml.safe_load(m.group(1))["warranty"] if m else {}
    return data
