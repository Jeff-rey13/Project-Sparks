"""Command line: `python -m app.cli seed|metrics|process|ais-fetch|ais-shortlist|ais-build|ais-weather|ais-utc-check|ais-assess|ais-label`."""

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
    p.add_argument(
        "cmd",
        choices=[
            "seed",
            "metrics",
            "process",
            "ais-fetch",
            "ais-shortlist",
            "ais-build",
            "ais-weather",
            "ais-utc-check",
            "ais-assess",
            "ais-label",
        ],
    )
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--start", help="ais-fetch: first day, YYYY-MM-DD")
    p.add_argument("--end", help="ais-fetch: last day, YYYY-MM-DD (default: same as --start)")
    p.add_argument("--keep-raw", action="store_true", help="ais-fetch: keep the downloaded zip files")
    p.add_argument("--mmsi", nargs="+", type=int, help="ais-build: MMSI numbers of the chosen ships")
    p.add_argument("--ship", nargs="+", help="ais-weather, ais-utc-check, ais-assess: ship codes, e.g. SHIP-A SHIP-K")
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
    elif a.cmd == "ais-fetch":
        from datetime import date

        from app.realdata import ais

        if not a.start:
            p.error("ais-fetch needs --start")
        ais.fetch(date.fromisoformat(a.start), date.fromisoformat(a.end or a.start), keep_raw=a.keep_raw)
    elif a.cmd == "ais-shortlist":
        from app.realdata import shortlist

        df = shortlist.screen()
        out = shortlist.write(df)
        cols = ["mmsi", "length_m", "days_seen", "steaming_hours", "longest_run_h", "runs_24h"]
        print(df[cols].head(15).to_string(index=False))
        print(f"{len(df)} ships screened; full list (with names, local only) in {out}")
    elif a.cmd == "ais-build":
        from app.realdata import store

        if not a.mmsi:
            p.error("ais-build needs --mmsi")
        print(json.dumps(store.build(a.mmsi), indent=2))
    elif a.cmd == "ais-label":
        from app.realdata import labels

        print(json.dumps(labels.run(), indent=2))
    elif a.cmd == "ais-assess":
        from app.realdata import clause

        if not a.ship:
            p.error("ais-assess needs --ship")
        print(json.dumps(clause.run(a.ship), indent=2))
    elif a.cmd in ("ais-weather", "ais-utc-check"):
        from app.realdata import weather

        if not a.ship:
            p.error(f"{a.cmd} needs --ship")
        if a.cmd == "ais-weather":
            print(json.dumps(weather.fetch(a.ship), indent=2))
            print(json.dumps(weather.build(a.ship), indent=2))
        else:
            print(weather.time_offset_check(a.ship).to_string(index=False))


if __name__ == "__main__":
    main()
