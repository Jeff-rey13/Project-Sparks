"""F1: load a dataset into DuckDB, validate it, store findings and statuses."""

from __future__ import annotations

import io
import json
from datetime import datetime, time
from typing import Any

import pandas as pd
from pydantic import ValidationError

from app import db
from app.data.generator import REPORT_COLUMNS, Generated, generate, write_outputs
from app.pipeline.models import Finding, NoonReport
from app.pipeline.rules import row_status, validate
from app.standards import svd

MAX_UPLOAD_BYTES = 5 * 1024 * 1024


def _clean(v: Any) -> Any:
    if isinstance(v, float) and v != v:
        return None
    return v


def store_reports(cur: Any, reports: pd.DataFrame) -> list[Finding]:
    """Validate and (re)write noon_reports + findings. Returns findings."""
    findings = validate(reports)
    status = row_status(findings, [int(x) for x in reports["report_id"]])
    df = reports[REPORT_COLUMNS].copy()
    df["status"] = df["report_id"].map(status)
    cur.execute("DELETE FROM noon_reports")
    cur.execute("DELETE FROM findings WHERE rule_id <> 'V-007'")
    cur.register("df_reports", df)
    cur.execute("INSERT INTO noon_reports SELECT * FROM df_reports")
    cur.unregister("df_reports")
    _write_findings(cur, findings)
    return findings


def _write_findings(cur: Any, findings: list[Finding]) -> None:
    start = cur.execute("SELECT coalesce(max(finding_id), 0) FROM findings").fetchone()[0]
    rows = [
        (start + i + 1, f.report_id, f.rule_id, f.severity, f.message, json.dumps(f.values))
        for i, f in enumerate(findings)
    ]
    if rows:
        cur.executemany("INSERT INTO findings VALUES (?, ?, ?, ?, ?, ?)", rows)


def refresh_status(cur: Any) -> None:
    """Recompute noon_reports.status from all findings (incl. V-007)."""
    cur.execute("""
        UPDATE noon_reports SET status = coalesce((
            SELECT CASE WHEN count(*) = 0 THEN NULL
                        WHEN bool_or(severity = 'error') THEN 'error' ELSE 'warning' END
            FROM findings f WHERE f.report_id = noon_reports.report_id), 'ok')
    """)


def load_generated(g: Generated) -> dict[str, Any]:
    """Replace the dataset with a generated sample (reports, voyages, emails, ground truth)."""
    with db.cursor() as cur:
        for t in db.DATASET_TABLES:
            cur.execute(f"DELETE FROM {t}")
        findings = store_reports(cur, g.reports)
        cur.register("v", g.voyages)
        cur.execute("INSERT INTO voyages SELECT * FROM v")
        cur.unregister("v")
        ev = g.events.reset_index(drop=True).copy()
        ev.insert(0, "event_id", range(1, len(ev) + 1))
        cur.register("e", ev[["event_id", "date", "type", "source"]])
        cur.execute("INSERT INTO events SELECT * FROM e")
        cur.unregister("e")
        msgs = []
        dates = dict(zip(g.reports["report_id"], g.reports["report_date"], strict=True))
        for rid, body in g.emails.items():
            received = datetime.combine(pd.Timestamp(dates[rid]).date(), time(12, 30))
            msgs.append((rid, received, body, g.email_styles[rid], "new", None))
        cur.executemany("INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?)", msgs)
        cur.register("ge", g.errors)
        cur.execute("INSERT INTO gt_errors SELECT report_id, error_id, detail FROM ge")
        cur.unregister("ge")
        cur.register("gr", g.remarks)
        cur.execute("INSERT INTO gt_remarks SELECT report_id, labels, affected_hours FROM gr")
        cur.unregister("gr")
    return {"reports": len(g.reports), "findings": len(findings), "emails": len(g.emails)}


def reset_sample(seed: int = 42, days: int = 180, write_files: bool = True) -> dict[str, Any]:
    g = generate(seed=seed, days=days)
    if write_files:
        write_outputs(g, db.DATA_DIR)
    summary = load_generated(g)
    from app.analysis.run import run_analysis  # local import: analysis depends on pipeline

    summary["analysis"] = run_analysis()
    return summary


def parse_csv(content: bytes) -> tuple[pd.DataFrame, list[str]]:
    """Parse and validate an uploaded CSV. Returns (frame, row errors)."""
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("The file is larger than 5 MB. Upload a smaller CSV.")
    try:
        raw = pd.read_csv(io.BytesIO(content), dtype=str, keep_default_na=False)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"The file couldn't be read as CSV: {exc}") from exc
    cols = {
        svd.IMO_TO_FIELD.get(str(c).strip().split()[0].upper(), str(c)) if str(c).strip() else str(c)
        for c in raw.columns
    }
    needed = {"report_date", "voyage_id", "leg_status"}
    if not needed.issubset(cols):
        raise ValueError(f"The CSV is missing required columns: {', '.join(sorted(needed - cols))}.")
    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    for i, rec in enumerate(raw.to_dict("records"), start=2):
        rec = svd.from_svd_columns(rec)  # accept SVD headers (IMO data numbers) and SVD value formats
        data = {k: (v if v != "" else None) for k, v in rec.items() if k in REPORT_COLUMNS}
        data["source"] = "csv"
        try:
            m = NoonReport.model_validate(data)
        except ValidationError as exc:
            errors.append(f"Line {i}: {exc.errors()[0]['loc'][0]} {exc.errors()[0]['msg']}")
            continue
        rows.append(m.model_dump())
    df = pd.DataFrame(rows)
    if not df.empty:
        df["report_id"] = range(1, len(df) + 1)
    return df, errors


def load_csv(content: bytes) -> dict[str, Any]:
    df, errors = parse_csv(content)
    if df.empty:
        raise ValueError("No valid rows found in the CSV. " + "; ".join(errors[:3]))
    with db.cursor() as cur:
        for t in db.DATASET_TABLES:
            cur.execute(f"DELETE FROM {t}")
        findings = store_reports(cur, df)
        vg = (
            df.groupby("voyage_id")
            .agg(start_date=("report_date", "min"), end_date=("report_date", "max"), condition=("leg_status", "first"))
            .reset_index()
        )
        for r in vg.to_dict("records"):
            cur.execute(
                "INSERT INTO voyages VALUES (?, '', '', ?, ?, ?, 0)",
                [r["voyage_id"], r["start_date"], r["end_date"], r["condition"]],
            )
    from app.analysis.run import run_analysis

    analysis = run_analysis()
    return {"reports": len(df), "rejected_rows": errors, "findings": len(findings), "analysis": analysis}
