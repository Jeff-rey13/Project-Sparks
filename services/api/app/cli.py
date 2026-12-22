"""Command line: `python -m app.cli seed|metrics|process`."""

from __future__ import annotations

import argparse
import json

from fastapi.testclient import TestClient


def _metrics_table(m: dict) -> str:  # type: ignore[type-arg]
    v = m.get("validation", {})
    fs = m.get("fouling_slope", {})
    cd = m.get("cleaning_detection", {})
    rows = [
        ("Validation recall", f"{v.get('recall', 0):.0%}", ">= 95%"),
        ("Validation precision", f"{v.get('precision', 0):.0%}", ">= 90%"),
        ("Baseline model MAPE (holdout)", f"{m.get('model_mape_pct')}%", "<= 5%"),
        ("  gradient boosting, same holdout", f"{m.get('gradient_boosting_mape_pct')}%", "(comparison)"),
        (
            "Fouling slope (est. vs true %/month)",
            f"{fs.get('estimated_pct_per_month')} vs {fs.get('true_pct_per_month')} ({fs.get('error_pct')}% off)",
            "<= ±25%",
        ),
        (
            "Hull cleaning detected",
            f"{cd.get('detected_date')} (true {cd.get('true_date')}, {cd.get('error_days')} d)",
            "±3 days",
        ),
    ]
    w = max(len(r[0]) for r in rows)
    lines = [f"| {'Metric'.ljust(w)} | Result | Target |", f"|{'-' * (w + 2)}|---|---|"]
    lines += [f"| {a.ljust(w)} | {b} | {c} |" for a, b, c in rows]
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["seed", "metrics", "process"])
    p.add_argument("--seed", type=int, default=42)
    a = p.parse_args()
    if a.cmd == "seed":
        from app.pipeline.ingest import reset_sample

        print(json.dumps(reset_sample(seed=a.seed), indent=2, default=str))
    elif a.cmd == "metrics":
        from app.main import app

        with TestClient(app) as c:
            m = c.get("/api/metrics").json()
        print(_metrics_table(m))
    elif a.cmd == "process":
        from app.llm.jobs.batch import process_all

        for ev in process_all():
            print(ev)


if __name__ == "__main__":
    main()
