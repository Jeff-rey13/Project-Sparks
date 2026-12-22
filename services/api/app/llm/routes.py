"""HTTP routes for the LLM jobs (L1-L6) and evals."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from app import db
from app.llm.jobs import ask as ask_job
from app.llm.jobs import batch, investigate, parser, query, remarks, reports
from app.llm.providers import ollama

router = APIRouter(prefix="/api")
CORRECTIONS = Path(__file__).resolve().parents[1] / "evals" / "datasets" / "l1_corrections.jsonl"


def _sse(events: Iterator[dict[str, Any]]) -> EventSourceResponse:
    def gen() -> Iterator[dict[str, str]]:
        try:
            for ev in events:
                yield {"event": ev.get("type", "message"), "data": json.dumps(ev, default=str)}
        except ollama.LLMUnavailable as exc:
            yield {"event": "error", "data": json.dumps({"type": "error", "message": str(exc)})}
        except Exception as exc:  # noqa: BLE001
            yield {"event": "error", "data": json.dumps({"type": "error", "message": f"Something went wrong: {exc}"})}

    return EventSourceResponse(gen())


def _llm_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ollama.LLMUnavailable):
        return HTTPException(503, str(exc))
    return HTTPException(500, f"The model returned something unusable: {exc}")


# ---------------------------------------------------------------- inbox (L1 + L2)


@router.get("/inbox")
def inbox() -> list[dict[str, Any]]:
    with db.cursor() as cur:
        df = cur.execute("""
            SELECT m.message_id, m.received_at, m.style_hint, m.parse_status, m.report_id,
                   substr(m.raw_text, 1, 90) AS preview,
                   (SELECT count(*) FROM extractions e WHERE e.message_id = m.message_id AND e.uncertain) AS n_uncertain
            FROM messages m ORDER BY m.received_at DESC, m.message_id DESC""").df()
    df["received_at"] = df["received_at"].astype(str)
    out: list[dict[str, Any]] = json.loads(df.to_json(orient="records"))
    return out


def _extraction(message_id: int) -> dict[str, Any] | None:
    with db.cursor() as cur:
        rows = cur.execute(
            "SELECT field, value, uncertain, source_span_start, source_span_end, corrected_value "
            "FROM extractions WHERE message_id = ?",
            [message_id],
        ).fetchall()
    if not rows:
        return None
    return {
        r[0]: {
            "value": json.loads(r[1]) if r[1] else None,
            "uncertain": r[2],
            "span": [r[3], r[4]] if r[3] is not None else None,
            "corrected": json.loads(r[5]) if r[5] else None,
        }
        for r in rows
    }


@router.get("/inbox/{message_id}")
def inbox_item(message_id: int) -> dict[str, Any]:
    with db.cursor() as cur:
        row = cur.execute(
            "SELECT message_id, received_at, raw_text, style_hint, parse_status, report_id "
            "FROM messages WHERE message_id = ?",
            [message_id],
        ).fetchone()
    if not row:
        raise HTTPException(404, f"Email {message_id} not found.")
    return {
        "message_id": row[0],
        "received_at": str(row[1]),
        "raw_text": row[2],
        "style_hint": row[3],
        "parse_status": row[4],
        "report_id": row[5],
        "fields": _extraction(message_id),
    }


@router.post("/inbox/{message_id}/parse")
def inbox_parse(message_id: int, fresh: bool = False) -> dict[str, Any]:
    item = inbox_item(message_id)
    try:
        res = parser.parse_email(item["raw_text"], pd.Timestamp(item["received_at"]).year, use_cache=not fresh)
    except Exception as exc:  # noqa: BLE001
        raise _llm_error(exc) from exc
    batch.store_extraction(message_id, res)
    return {
        **inbox_item(message_id),
        "stats": res["stats"],
        "span_failures": res["span_failures"],
        "model": res["model"],
        "prompt_version": res["prompt_version"],
    }


class AcceptBody(BaseModel):
    corrections: dict[str, Any] = Field(default_factory=dict)


@router.post("/inbox/{message_id}/accept")
def inbox_accept(message_id: int, body: AcceptBody) -> dict[str, Any]:
    from app.pipeline.ingest import store_reports
    from app.pipeline.models import NoonReport

    item = inbox_item(message_id)
    fields = item["fields"]
    if not fields:
        raise HTTPException(409, "Parse this email before accepting it.")
    values = {k: v["value"] for k, v in fields.items()}
    for k, v in body.corrections.items():
        if k in values:
            values[k] = v
    with db.cursor() as cur:
        reports_df = cur.execute("SELECT * FROM noon_reports ORDER BY report_id").df().drop(columns=["status"])
        vid = values.get("voyage_id")
        if not vid and values.get("report_date"):
            r = cur.execute(
                "SELECT voyage_id FROM voyages WHERE ?::DATE BETWEEN start_date AND end_date", [values["report_date"]]
            ).fetchone()
            vid = r[0] if r else None
        leg = cur.execute("SELECT condition FROM voyages WHERE voyage_id = ?", [vid]).fetchone()
    try:
        rep = NoonReport.model_validate(
            {**values, "voyage_id": vid or "V00", "source": "email", "leg_status": leg[0] if leg else "laden"}
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"The extracted values don't form a valid report: {exc}") from exc
    rid = item["report_id"] or message_id
    row = rep.model_dump()
    row["report_id"] = rid
    reports_df = reports_df[reports_df["report_id"] != rid]
    reports_df = pd.concat([reports_df, pd.DataFrame([row])], ignore_index=True)
    reports_df["report_date"] = pd.to_datetime(reports_df["report_date"]).dt.date
    with db.cursor() as cur:
        findings = store_reports(cur, reports_df)
        for k, v in body.corrections.items():
            cur.execute(
                "UPDATE extractions SET corrected_value = ? WHERE message_id = ? AND field = ?",
                [json.dumps(v), message_id, k],
            )
        cur.execute(
            "UPDATE messages SET parse_status = 'accepted', report_id = ? WHERE message_id = ?", [rid, message_id]
        )
    if body.corrections:  # manual corrections become new L1 eval cases
        CORRECTIONS.parent.mkdir(parents=True, exist_ok=True)
        with open(CORRECTIONS, "a", encoding="utf-8") as f:
            f.write(
                json.dumps({"message_id": message_id, "email": item["raw_text"], "expected": {**values}}, default=str)
                + "\n"
            )
    from app.analysis.run import run_analysis

    run_analysis()
    mine = [f.model_dump() for f in findings if f.report_id == rid]
    return {
        "report_id": rid,
        "findings": mine,
        "status": "error" if any(f["severity"] == "error" for f in mine) else ("warning" if mine else "ok"),
    }


@router.post("/jobs/process")
def jobs_process() -> EventSourceResponse:
    return _sse(batch.process_all())


@router.get("/jobs/process")
def jobs_state() -> dict[str, Any]:
    return batch.state()


@router.post("/reports/{report_id}/interpret-remark")
def interpret_remark(report_id: int) -> dict[str, Any]:
    with db.cursor() as cur:
        r = cur.execute("SELECT remarks FROM noon_reports WHERE report_id = ?", [report_id]).fetchone()
    if r is None:
        raise HTTPException(404, f"Report {report_id} not found.")
    try:
        res = remarks.interpret(r[0] or "")
    except Exception as exc:  # noqa: BLE001
        raise _llm_error(exc) from exc
    remarks.store(report_id, res)
    return res


# ---------------------------------------------------------------- L3, L4, L5


@router.post("/reports/{report_id}/draft-query")
def draft_query(report_id: int, fresh: bool = False) -> dict[str, Any]:
    from app.main import report as get_report

    rep = get_report(report_id)
    errs = [f for f in rep["findings"] if f["rule_id"] != "V-007"]
    if not errs:
        raise HTTPException(409, "This report has no data errors to query.")
    try:
        return query.draft(rep, errs, use_cache=not fresh)
    except Exception as exc:  # noqa: BLE001
        raise _llm_error(exc) from exc


@router.post("/anomalies/{date}/investigate")
def investigate_day(date: str, fresh: bool = False) -> EventSourceResponse:
    return _sse(investigate.investigate(date, use_cache=not fresh))


@router.post("/reports/voyage/{voyage_id}")
def voyage_report(voyage_id: str, fresh: bool = False) -> dict[str, Any]:
    try:
        return reports.write("voyage", voyage_id, use_cache=not fresh)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _llm_error(exc) from exc


@router.post("/reports/weekly")
def weekly_report(fresh: bool = False) -> dict[str, Any]:
    try:
        return reports.write("weekly", use_cache=not fresh)
    except Exception as exc:  # noqa: BLE001
        raise _llm_error(exc) from exc


# ---------------------------------------------------------------- L6


class ChatBody(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    history: list[dict[str, str]] = Field(default_factory=list)
    context: dict[str, Any] = Field(default_factory=dict)


@router.post("/assistant/chat")
def chat(body: ChatBody) -> EventSourceResponse:
    return _sse(ask_job.ask(body.message, body.history, body.context))


# ---------------------------------------------------------------- evals


@router.get("/evals/runs")
def eval_runs(job: str | None = None) -> list[dict[str, Any]]:
    with db.cursor() as cur:
        df = cur.execute(
            """SELECT run_id, timestamp, job, model, prompt_version, scores_json FROM eval_runs
                            WHERE (? IS NULL OR job = ?) ORDER BY timestamp DESC""",
            [job, job],
        ).df()
    out = []
    for r in df.to_dict("records"):
        s = json.loads(r.pop("scores_json"))
        out.append(
            {
                **r,
                "timestamp": str(r["timestamp"]),
                "summary": s.get("summary", {}),
                "main_metric": s.get("main_metric"),
                "main_value": s.get("main_value"),
                "passed": s.get("passed"),
                "limit": s.get("limit"),
            }
        )
    if not out:
        from app.evals.runner import load_committed_runs

        out = load_committed_runs(job)
    return [{**r, "official": _is_official(r)} for r in out]


def _is_official(r: dict[str, Any]) -> bool:
    """A run of the shipped configuration: default model, active prompt version, full dataset.
    Comparison runs (other models, rejected prompts) and quick checks stay in the history but
    don't count as the headline score."""
    from app.evals.runner import PROMPT_JOB
    from app.llm import prompts

    job = r.get("job")
    if job not in PROMPT_JOB or r.get("limit"):
        return False
    return bool(
        r.get("model") == ollama.LLM_MODEL and r.get("prompt_version") == prompts.active_version(PROMPT_JOB[job])
    )


@router.get("/evals/runs/{run_id}")
def eval_run(run_id: str) -> dict[str, Any]:
    with db.cursor() as cur:
        r = cur.execute(
            "SELECT run_id, timestamp, job, model, prompt_version, scores_json FROM eval_runs WHERE run_id = ?",
            [run_id],
        ).fetchone()
    if not r:
        from app.evals.runner import load_committed_run

        res = load_committed_run(run_id)
        if res:
            return res
        raise HTTPException(404, f"Eval run {run_id} not found.")
    return {
        "run_id": r[0],
        "timestamp": str(r[1]),
        "job": r[2],
        "model": r[3],
        "prompt_version": r[4],
        **json.loads(r[5]),
    }


class EvalBody(BaseModel):
    job: str = "all"
    model: str | None = None
    prompt_version: str | None = None
    limit: int | None = None


_eval_state: dict[str, Any] = {"running": False, "message": "", "done": 0, "total": 0, "error": None}


@router.post("/evals/run")
def eval_start(body: EvalBody) -> dict[str, Any]:
    from app.evals.runner import run_jobs

    if _eval_state["running"]:
        raise HTTPException(409, "An eval run is already in progress.")

    def work() -> None:
        _eval_state.update(running=True, error=None, done=0, message="Starting")
        try:

            def cb(msg: str, done: int, total: int) -> None:
                _eval_state.update(message=msg, done=done, total=total)

            run_jobs(body.job, model=body.model, prompt_version=body.prompt_version, limit=body.limit, progress=cb)
        except Exception as exc:  # noqa: BLE001
            _eval_state["error"] = str(exc)
        finally:
            _eval_state["running"] = False

    threading.Thread(target=work, daemon=True).start()
    return {"started": True}


@router.get("/evals/status")
def eval_status() -> dict[str, Any]:
    return dict(_eval_state)
