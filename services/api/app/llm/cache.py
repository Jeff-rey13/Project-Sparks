"""LLM result cache in DuckDB, keyed by input + job + prompt version + model."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from app import db


def key(job: str, prompt_version: str, model: str, payload: Any) -> str:
    blob = json.dumps({"job": job, "v": prompt_version, "m": model, "p": payload}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def get(k: str) -> Any | None:
    with db.cursor() as cur:
        row = cur.execute("SELECT output_json FROM llm_cache WHERE hash = ?", [k]).fetchone()
    return json.loads(row[0]) if row else None


def put(k: str, job: str, prompt_version: str, model: str, output: Any) -> None:
    with db.cursor() as cur:
        cur.execute("DELETE FROM llm_cache WHERE hash = ?", [k])
        cur.execute(
            "INSERT INTO llm_cache VALUES (?, ?, ?, ?, ?, ?)",
            [k, job, prompt_version, model, json.dumps(output, default=str), datetime.now()],
        )
