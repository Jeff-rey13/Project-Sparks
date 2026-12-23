"""Eval runner: `python -m app.evals.runner --job all|L1|...|L7 [--model M] [--prompt vN] [--limit N]`.

Writes evals/results/<timestamp>_<job>.json, a row in eval_runs, prints a Markdown
summary, and applies the regression gate (main metric may not drop more than 5
points below evals/baseline.json).
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from app import db
from app.baselines import regex_parser
from app.evals import datasets as D
from app.evals import scorer as S
from app.llm.providers import ollama

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
BASELINE = HERE / "baseline.json"
JOBS = ["L1", "L2", "L3", "L4", "L5", "L6", "L7"]
MAIN = {
    "L1": "numeric_accuracy",
    "L2": "macro_f1",
    "L3": "coverage",
    "L4": "top1_accuracy",
    "L5": "required_facts",
    "L6": "tool_accuracy",
    "L7": "memo_checks_passed",
}
TARGET = {"L1": 0.95, "L2": 0.85, "L3": 1.0, "L4": 0.75, "L5": 1.0, "L6": 0.90, "L7": 1.0}
Progress = Callable[[str, int, int], None]


def _noop(msg: str, done: int, total: int) -> None:
    print(f"  [{done}/{total}] {msg}", file=sys.stderr)


# ---------------------------------------------------------------- per job


def eval_l1(model: str, version: str | None, limit: int | None, progress: Progress) -> dict[str, Any]:
    from app.llm.jobs.parser import parse_date, parse_email, parse_position

    cases = D.l1_cases()[:limit] if limit else D.l1_cases()
    rows, fails = [], []
    for i, c in enumerate(cases):
        progress(c["id"], i, len(cases))
        t = time.perf_counter()
        res = parse_email(c["email"], c["year"], model=model, version=version)
        dt = time.perf_counter() - t
        got = res["report"]
        exp = c["expected"]
        num_ok = {k: S.num_equal(got.get(k), exp.get(k)) for k in D.L1_NUMERIC if k in exp}
        pos_ok = S.num_equal(got.get("lat"), exp.get("lat"), 0.02) and S.num_equal(got.get("lon"), exp.get("lon"), 0.02)
        date_ok = got.get("report_date") == exp.get("report_date")
        # regex baseline on the same email
        rx = regex_parser.parse(c["email"])
        rx_num = {k: S.num_equal(rx.get(k), exp.get(k)) for k in D.L1_NUMERIC if k in exp}
        rlat, rlon = parse_position(rx.get("position_text"))
        rd = parse_date(rx.get("date_text"), c["year"])
        rows.append(
            {
                "id": c["id"],
                "style": c["style"],
                "numeric_correct": sum(num_ok.values()),
                "numeric_total": len(num_ok),
                "position_ok": pos_ok,
                "date_ok": date_ok,
                "span_failures": len(res["span_failures"]),
                "uncertain": len(res["uncertain"]),
                "regex_numeric_correct": sum(rx_num.values()),
                "regex_position_ok": S.num_equal(rlat, exp.get("lat"), 0.02)
                and S.num_equal(rlon, exp.get("lon"), 0.02),
                "regex_date_ok": (rd.isoformat() if rd else None) == exp.get("report_date"),
                "seconds": round(dt, 2),
                "cached": res["stats"].get("cached", False),
            }
        )
        wrong = {k: {"expected": exp.get(k), "got": got.get(k)} for k, ok in num_ok.items() if not ok}
        if not pos_ok:
            wrong["position"] = {"expected": [exp.get("lat"), exp.get("lon")], "got": [got.get("lat"), got.get("lon")]}
        if not date_ok:
            wrong["report_date"] = {"expected": exp.get("report_date"), "got": got.get("report_date")}
        if wrong or res["span_failures"]:
            fails.append(
                {
                    "id": c["id"],
                    "style": c["style"],
                    "wrong": wrong,
                    "span_failures": res["span_failures"],
                    "input": c["email"][:600],
                }
            )

    def acc(rs: list[dict[str, Any]], key: str = "numeric_correct") -> float:
        tot = sum(r["numeric_total"] for r in rs)
        return round(sum(r[key] for r in rs) / tot, 4) if tot else 0.0

    styles = sorted({r["style"] for r in rows})
    per_style = {
        s: {
            "llm": acc([r for r in rows if r["style"] == s]),
            "regex": acc([r for r in rows if r["style"] == s], "regex_numeric_correct"),
            "n": sum(1 for r in rows if r["style"] == s),
        }
        for s in styles
    }
    fresh = [r["seconds"] for r in rows if not r["cached"]]
    return {
        "main_value": acc(rows),
        "summary": {
            "numeric_accuracy": acc(rows),
            "regex_numeric_accuracy": acc(rows, "regex_numeric_correct"),
            "position_accuracy": round(sum(r["position_ok"] for r in rows) / len(rows), 4),
            "date_accuracy": round(sum(r["date_ok"] for r in rows) / len(rows), 4),
            "span_failures": sum(r["span_failures"] for r in rows),
            "emails": len(rows),
            "seconds_per_email": round(statistics.mean(fresh), 2) if fresh else None,
        },
        "per_category": per_style,
        "failures": fails,
        "cases": rows,
    }


def eval_l2(model: str, version: str | None, limit: int | None, progress: Progress) -> dict[str, Any]:
    from app.llm.jobs.remarks import interpret

    cases = D.l2_cases()[:limit] if limit else D.l2_cases()
    pairs, rows, fails = [], [], []
    hours_ok = hours_n = 0
    for i, c in enumerate(cases):
        progress(c["id"], i, len(cases))
        res = interpret(c["remark"], model=model, version=version)
        pairs.append((c["labels"], res["labels"]))
        ok = set(c["labels"]) == set(res["labels"])
        partial = {"engine", "drifting", "passage"} & set(c["labels"])
        if partial and c["hours"] > 0:
            hours_n += 1
            got = res["affected_hours"]
            hours_ok += got is not None and abs(got - c["hours"]) <= 1
        rows.append({"id": c["id"], "expected": c["labels"], "got": res["labels"], "exact": ok})
        if not ok:
            fails.append(
                {
                    "id": c["id"],
                    "input": c["remark"],
                    "expected": c["labels"],
                    "got": res["labels"],
                    "reason": res["reason"],
                }
            )
    f1 = S.macro_f1(pairs)
    return {
        "main_value": f1["macro_f1"],
        "summary": {
            "macro_f1": f1["macro_f1"],
            "exact_match": round(sum(r["exact"] for r in rows) / len(rows), 4),
            "hours_within_1h": round(hours_ok / hours_n, 4) if hours_n else None,
            "remarks": len(rows),
        },
        "per_category": f1["per_label"],
        "failures": fails,
        "cases": rows,
    }


def eval_l3(model: str, version: str | None, limit: int | None, progress: Progress) -> dict[str, Any]:
    from app.llm.jobs.query import draft

    cases = D.l3_cases()[:limit] if limit else D.l3_cases()
    rows, fails = [], []
    for i, c in enumerate(cases):
        progress(c["id"], i, len(cases))
        d = draft(c["report"], c["findings"], model=model, version=version)
        covered = [S.finding_covered(d["body"], f) for f in c["findings"]]
        wc = S.word_count(d["body"])
        rows.append(
            {
                "id": c["id"],
                "findings": len(covered),
                "covered": sum(covered),
                "violations": len(d["grounding"]["violations"]),
                "words": wc,
                "within_limit": wc <= 150,
            }
        )
        if not all(covered) or d["grounding"]["violations"] or wc > 150:
            fails.append(
                {
                    "id": c["id"],
                    "rules": [f["rule_id"] for f in c["findings"]],
                    "covered": covered,
                    "violations": d["grounding"]["violations"],
                    "words": wc,
                    "output": d["body"],
                }
            )
    tf = sum(r["findings"] for r in rows)
    cov = round(sum(r["covered"] for r in rows) / tf, 4) if tf else 0.0
    return {
        "main_value": cov,
        "summary": {
            "coverage": cov,
            "grounding_violations": sum(r["violations"] for r in rows),
            "within_word_limit": round(sum(r["within_limit"] for r in rows) / len(rows), 4),
            "reports": len(rows),
        },
        "per_category": {},
        "failures": fails,
        "cases": rows,
    }


def eval_l4(
    model: str, version: str | None, limit: int | None, progress: Progress, think: bool = False
) -> dict[str, Any]:
    from app.llm.jobs.investigate import investigate

    cases = D.l4_cases()[:limit] if limit else D.l4_cases()
    rows, fails = [], []
    for i, c in enumerate(cases):
        progress(c["id"], i, len(cases))
        final: dict[str, Any] = {}
        for ev in investigate(c["date"], model=model, version=version, think=think):
            if ev.get("type") == "final":
                final = ev
        top = final.get("verdict", {}).get("top_cause")
        ok = top == c["cause"]
        rows.append(
            {
                "id": c["id"],
                "expected": c["cause"],
                "got": top,
                "correct": ok,
                "violations": len(final.get("grounding", {}).get("violations", [])),
                "tools": final.get("tools_used", []),
                "seconds": final.get("stats", {}).get("total_s"),
            }
        )
        if not ok:
            fails.append(
                {"id": c["id"], "date": c["date"], "expected": c["cause"], "got": top, "verdict": final.get("verdict")}
            )
    acc = round(sum(r["correct"] for r in rows) / len(rows), 4) if rows else 0.0
    per = {}
    for cause in sorted({r["expected"] for r in rows}):
        rs = [r for r in rows if r["expected"] == cause]
        per[cause] = {"accuracy": round(sum(r["correct"] for r in rs) / len(rs), 3), "n": len(rs)}
    return {
        "main_value": acc,
        "summary": {
            "top1_accuracy": acc,
            "grounding_violations": sum(r["violations"] for r in rows),
            "days": len(rows),
            "think": think,
        },
        "per_category": per,
        "failures": fails,
        "cases": rows,
    }


def eval_l5(model: str, version: str | None, limit: int | None, progress: Progress) -> dict[str, Any]:
    from app.llm.jobs.reports import write

    cases = D.l5_cases()[:limit] if limit else D.l5_cases()
    rows, fails = [], []
    for i, c in enumerate(cases):
        progress(c["id"], i, len(cases))
        r = write(c["kind"], c["voyage_id"], model=model, version=version)
        inp = r["input"]
        if c["kind"] == "voyage":
            must = {
                "voyage_id": inp["voyage_id"] in r["text"],
                "distance": S.number_in_text(inp["distance_nm"], r["text"]),
                "co2": S.number_in_text(inp["co2_t"], r["text"]),
                "fuel": S.number_in_text(inp["me_fuel_t"], r["text"]),
            }
            length_ok = 120 <= r["word_count"] <= 280
        else:
            must = {
                "trend_heading": "performance trend" in r["text"].lower(),
                "quality_heading": "data quality" in r["text"].lower(),
                "actions_heading": "recommended actions" in r["text"].lower(),
            }
            length_ok = r["word_count"] <= 260
        rows.append(
            {
                "id": c["id"],
                "facts": sum(must.values()),
                "facts_total": len(must),
                "violations": len(r["grounding"]["violations"]),
                "words": r["word_count"],
                "length_ok": length_ok,
            }
        )
        if not all(must.values()) or r["grounding"]["violations"]:
            fails.append(
                {
                    "id": c["id"],
                    "missing": [k for k, v in must.items() if not v],
                    "violations": r["grounding"]["violations"],
                    "output": r["text"],
                }
            )
    tot = sum(r["facts_total"] for r in rows)
    facts = round(sum(r["facts"] for r in rows) / tot, 4) if tot else 0.0
    return {
        "main_value": facts,
        "summary": {
            "required_facts": facts,
            "grounding_violations": sum(r["violations"] for r in rows),
            "length_ok": round(sum(r["length_ok"] for r in rows) / len(rows), 4),
            "reports": len(rows),
        },
        "per_category": {},
        "failures": fails,
        "cases": rows,
    }


def eval_l6(model: str, version: str | None, limit: int | None, progress: Progress) -> dict[str, Any]:
    from app.llm.jobs.ask import ask

    cases = D.l6_cases()[:limit] if limit else D.l6_cases()
    rows, fails = [], []
    for i, c in enumerate(cases):
        progress(c["id"], i, len(cases))
        t = time.perf_counter()
        final: dict[str, Any] = {}
        tools: list[str] = []
        cites = 0
        first: float | None = None
        for ev in ask(c["question"], model=model, version=version):
            if ev["type"] == "tool_call":
                tools.append(ev["name"])
            elif ev["type"] == "citation":
                cites += 1
            elif ev["type"] == "token" and first is None:
                first = time.perf_counter() - t
            elif ev["type"] in ("final", "error"):
                final = ev
        text = final.get("text", "") or ""
        refused = bool(final.get("refused")) or "I can only answer" in text
        tool_ok = refused if c.get("refuse") else bool(set(c["tools"]) & set(tools)) and not refused
        nums = [S.number_in_text(n, text) for n in c["numbers"]]
        row = {
            "id": c["id"],
            "category": c["category"],
            "tool_ok": tool_ok,
            "tools": tools,
            "numbers_ok": sum(nums),
            "numbers_total": len(nums),
            "citation": cites > 0 if c.get("doc") else None,
            "refusal_ok": refused == bool(c.get("refuse")),
            "violations": len(final.get("grounding", {}).get("violations", [])),
            "seconds": round(time.perf_counter() - t, 2),
            "ttft": round(first, 2) if first else None,
        }
        rows.append(row)
        if not tool_ok or not all(nums) or row["violations"] or (c.get("doc") and not cites):
            fails.append(
                {
                    "id": c["id"],
                    "question": c["question"],
                    "expected_tools": c["tools"],
                    "got_tools": tools,
                    "expected_numbers": c["numbers"],
                    "output": text,
                    "violations": final.get("grounding"),
                }
            )
    in_scope = [r for r in rows if r["category"] != "out_of_scope"]
    nt = sum(r["numbers_total"] for r in rows)
    docs = [r for r in rows if r["citation"] is not None]
    per = {}
    for cat in sorted({r["category"] for r in rows}):
        rs = [r for r in rows if r["category"] == cat]
        per[cat] = {"tool_accuracy": round(sum(r["tool_ok"] for r in rs) / len(rs), 3), "n": len(rs)}
    secs = [r["seconds"] for r in in_scope]
    ttft = [r["ttft"] for r in in_scope if r["ttft"]]
    tool_acc = round(sum(r["tool_ok"] for r in rows) / len(rows), 4)
    return {
        "main_value": tool_acc,
        "summary": {
            "tool_accuracy": tool_acc,
            "numeric_accuracy": round(sum(r["numbers_ok"] for r in rows) / nt, 4) if nt else None,
            "citation_rate": round(sum(r["citation"] for r in docs) / len(docs), 4) if docs else None,
            "refusal_correct": round(sum(r["refusal_ok"] for r in rows) / len(rows), 4),
            "grounding_violations": sum(r["violations"] for r in rows),
            "median_seconds": round(statistics.median(secs), 1) if secs else None,
            "median_ttft_s": round(statistics.median(ttft), 2) if ttft else None,
            "questions": len(rows),
        },
        "per_category": per,
        "failures": fails,
        "cases": rows,
    }


def eval_l7(model: str, version: str | None, limit: int | None, progress: Progress) -> dict[str, Any]:
    from app.llm.jobs.claim import memo_from_input

    cases = D.l7_cases()[:limit] if limit else D.l7_cases()
    keys = (
        "verdict_line",
        "sections",
        "passages",
        "passages_real",
        "objections_from_data",
        "reasons_correct",
        "grounding",
    )
    rows, fails = [], []
    for i, c in enumerate(cases):
        progress(c["id"], i, len(cases))
        t = time.perf_counter()
        r = memo_from_input(c["input"], model=model, version=version, use_cache=False)
        ch = r["checks"]
        rows.append(
            {
                "id": c["id"],
                "ok": bool(ch["all_ok"]),
                "first_draft_ok": bool(ch["all_ok"]) and not r["reprompted"],
                "words": r["word_count"],
                "latency_s": round(time.perf_counter() - t, 2),
                **{k: bool(ch[k]) for k in keys},
            }
        )
        if not ch["all_ok"]:
            fails.append({"id": c["id"], "failed": [k for k in keys if not ch[k]], "output": r["text"]})
    n = len(rows) or 1
    passed = round(sum(r["ok"] for r in rows) / n, 4)
    return {
        "main_value": passed,
        "summary": {
            "memo_checks_passed": passed,
            "first_draft_passed": round(sum(r["first_draft_ok"] for r in rows) / n, 4),
            **{k: round(sum(r[k] for r in rows) / n, 4) for k in keys},
            "median_words": statistics.median([r["words"] for r in rows]) if rows else 0,
            "memos": len(rows),
        },
        "per_category": {},
        "failures": fails,
        "cases": rows,
    }


EVALS: dict[str, Callable[..., dict[str, Any]]] = {
    "L1": eval_l1,
    "L2": eval_l2,
    "L3": eval_l3,
    "L4": eval_l4,
    "L5": eval_l5,
    "L6": eval_l6,
    "L7": eval_l7,
}
PROMPT_JOB = {
    "L1": "parser",
    "L2": "remarks",
    "L3": "query",
    "L4": "investigate",
    "L5": "reports",
    "L6": "ask",
    "L7": "claim",
}


def run_job(
    job: str,
    model: str | None = None,
    prompt_version: str | None = None,
    limit: int | None = None,
    progress: Progress = _noop,
    think: bool = False,
) -> dict[str, Any]:
    from app.llm import prompts

    model = model or ollama.LLM_MODEL
    version = prompt_version or prompts.active_version(PROMPT_JOB[job])
    t0 = time.perf_counter()
    fn = EVALS[job]
    res = fn(model, version, limit, progress, think) if job == "L4" else fn(model, version, limit, progress)
    ts = datetime.now()
    run_id = f"{ts:%Y%m%d-%H%M%S}-{job}-{model.replace(':', '_')}-{version}" + ("-think" if think else "")
    out = {
        "run_id": run_id,
        "timestamp": ts.isoformat(timespec="seconds"),
        "job": job,
        "model": model,
        "prompt_version": version,
        "main_metric": MAIN[job],
        "target": TARGET[job],
        "passed": res["main_value"] >= TARGET[job],
        "duration_s": round(time.perf_counter() - t0, 1),
        "limit": limit,
        **res,
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{run_id}.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    with db.cursor() as cur:
        cur.execute(
            "INSERT INTO eval_runs VALUES (?, ?, ?, ?, ?, ?)",
            [run_id, ts, job, model, version, json.dumps(out, default=str)],
        )
    return out


def run_jobs(
    job: str = "all",
    model: str | None = None,
    prompt_version: str | None = None,
    limit: int | None = None,
    progress: Progress = _noop,
    think: bool = False,
) -> list[dict[str, Any]]:
    jobs = JOBS if job.lower() == "all" else [j.strip().upper() for j in job.split(",")]
    out = []
    for j in jobs:

        def p(msg: str, d: int, t: int, _j: str = j) -> None:
            progress(f"{_j}: {msg}", d, t)

        out.append(run_job(j, model, prompt_version if len(jobs) == 1 else None, limit, p, think))
    return out


def regression_gate(results: list[dict[str, Any]]) -> list[str]:
    if not BASELINE.exists():
        return []
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    problems = []
    for r in results:
        b = base.get(r["job"])
        if b is not None and r.get("limit") is None and (b - r["main_value"]) * 100 > 5:
            problems.append(f"{r['job']} {r['main_metric']} fell from {b:.1%} to {r['main_value']:.1%}")
    return problems


def markdown(results: list[dict[str, Any]]) -> str:
    lines = ["| Job | Model | Prompt | Main metric | Result | Target | Key details |", "|---|---|---|---|---|---|---|"]
    for r in results:
        s = r["summary"]
        detail = ", ".join(f"{k} {v}" for k, v in s.items() if k != r["main_metric"])[:140]
        lines.append(
            f"| {r['job']} | {r['model']} | {r['prompt_version']} | {r['main_metric']} | "
            f"{r['main_value']:.1%} | {r['target']:.0%} | {detail} |"
        )
    return "\n".join(lines)


def load_committed_runs(job: str | None = None) -> list[dict[str, Any]]:
    out = []
    for p in sorted(RESULTS.glob("*.json"), reverse=True):
        try:
            r = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if job and r.get("job") != job:
            continue
        out.append(
            {
                k: r.get(k)
                for k in (
                    "run_id",
                    "timestamp",
                    "job",
                    "model",
                    "prompt_version",
                    "summary",
                    "main_metric",
                    "passed",
                    "limit",
                )
            }
            | {"main_value": r.get("main_value")}
        )
    return out


def load_committed_run(run_id: str) -> dict[str, Any] | None:
    p = RESULTS / f"{run_id}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", default="all")
    ap.add_argument("--model")
    ap.add_argument("--prompt")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--think", action="store_true", help="L4 only: thinking mode on")
    ap.add_argument("--set-baseline", action="store_true")
    a = ap.parse_args()
    res = run_jobs(a.job, a.model, a.prompt, a.limit, think=a.think)
    print(markdown(res))
    if a.set_baseline:
        base = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.exists() else {}
        base.update({r["job"]: r["main_value"] for r in res})
        BASELINE.write_text(json.dumps(base, indent=1), encoding="utf-8")
        print(f"Baseline updated: {BASELINE}")
    problems = regression_gate(res)
    if problems:
        print("\nREGRESSION GATE FAILED:\n- " + "\n- ".join(problems))
        sys.exit(1)


if __name__ == "__main__":
    main()
