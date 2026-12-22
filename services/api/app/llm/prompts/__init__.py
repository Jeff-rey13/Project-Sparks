"""Versioned prompts: app/llm/prompts/<job>/vN.yaml."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent


def available(job: str) -> list[str]:
    return sorted(p.stem for p in (HERE / job).glob("v*.yaml"))


def active_version(job: str) -> str:
    env = os.environ.get(f"PROMPT_{job.upper()}")
    versions = available(job)
    if env and env in versions:
        return env
    return versions[-1]


@lru_cache(maxsize=64)
def load(job: str, version: str | None = None) -> dict[str, Any]:
    v = version or active_version(job)
    with open(HERE / job / f"{v}.yaml", encoding="utf-8") as f:
        data: dict[str, Any] = yaml.safe_load(f)
    data["version"] = v
    return data
