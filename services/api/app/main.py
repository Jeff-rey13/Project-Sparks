"""Sparks API."""

from __future__ import annotations

import csv
import io
import json
import math
import os
from contextlib import asynccontextmanager
from typing import Any

import pandas as pd
from fastapi import FastAPI, File, HTTPException, Query, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from app import db
from app.analysis.run import get_meta, run_analysis, ship
from app.data.generator import load_config
from app.pipeline import ingest
from app.pipeline.models import Finding
from app.pipeline.rules import RULES, detection_metrics


@asynccontextmanager
async def lifespan(_: FastAPI):  # type: ignore[no-untyped-def]
    with db.cursor() as cur:
        n = (cur.execute("SELECT count(*) FROM noon_reports").fetchone() or (0,))[0]
    if n == 0:
        ingest.reset_sample()
    yield
    db.close()


app = FastAPI(title="Sparks API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    # NOONGUARD_CORS_ORIGINS adds comma-separated origins (the e2e suite serves the web app on port 3100).
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"]
    + [o.strip() for o in os.environ.get("NOONGUARD_CORS_ORIGINS", "").split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _records(df: pd.DataFrame) -> list[dict[str, Any]]:
    out = []
    for r in df.to_dict("records"):
        clean: dict[str, Any] = {}
        for k, v in r.items():
            if isinstance(v, float) and math.isnan(v):
                v = None
            elif isinstance(v, pd.Timestamp):
                v = str(v.date())
            elif hasattr(v, "isoformat"):
                v = v.isoformat()
            clean[k] = v
        out.append(clean)
    return out


def _query(sql: str, params: list[Any] | None = None) -> pd.DataFrame:
    with db.cursor() as cur:
        df: pd.DataFrame = cur.execute(sql, params or []).df()
    return df


# ---------------------------------------------------------------- system


@app.get("/api/health")
def health() -> dict[str, Any]:
    from app.llm.providers.ollama import status as llm_status

    with db.cursor() as cur:
        n = (cur.execute("SELECT count(*) FROM noon_reports").fetchone() or (0,))[0]
    return {"api": "ok", "reports": n, "llm": llm_status()}


@app.get("/api/ship")
def get_ship() -> dict[str, Any]:
    s = ship()
    v = _query("SELECT count(*) AS n, min(start_date) AS a, max(end_date) AS b FROM voyages").iloc[0]
    days = (pd.Timestamp(v["b"]) - pd.Timestamp(v["a"])).days + 1 if v["n"] else 0
    return {
        **s,
        "voyages": int(v["n"]),
        "days": int(days),
        "period": [str(pd.Timestamp(v["a"]).date()), str(pd.Timestamp(v["b"]).date())] if v["n"] else None,
    }


@app.post("/api/data/reset")
def reset(seed: int = 42) -> dict[str, Any]:
    return ingest.reset_sample(seed=seed)


@app.get("/api/data/schema")
def data_schema() -> dict[str, Any]:
    from app.data.generator import REPORT_COLUMNS
    from app.pipeline.models import REQUIRED_FIELDS

    cols = [c for c in REPORT_COLUMNS if c not in ("report_id", "source")]
    return {
        "columns": cols,
        "required": [c for c in REQUIRED_FIELDS if c in cols] + ["leg_status"],
        "max_mb": ingest.MAX_UPLOAD_BYTES // (1024 * 1024),
    }


@app.post("/api/data/upload")
async def upload(file: UploadFile = File(...)) -> dict[str, Any]:
    if not (file.filename or "").lower().endswith(".csv"):
        raise HTTPException(400, "Only CSV files are accepted. Export your noon reports as .csv and try again.")
    content = await file.read(ingest.MAX_UPLOAD_BYTES + 1)
    try:
        return ingest.load_csv(content)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


# ---------------------------------------------------------------- reports


@app.get("/api/reports")
def reports(voyage: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
    sql = """
        SELECT r.*, a.expected_fuel_t, a.excess_pct, a.excess_pct_smoothed, a.co2_t, a.is_anomaly,
               l.labels AS remark_labels, l.affected_hours AS remark_hours, l.reason AS remark_reason,
               (SELECT count(*) FROM findings f WHERE f.report_id = r.report_id) AS n_findings,
               (SELECT string_agg(DISTINCT f.rule_id, ',') FROM findings f WHERE f.report_id = r.report_id) AS rules
        FROM noon_reports r
        LEFT JOIN analysis_daily a USING (report_id)
        LEFT JOIN remark_labels l USING (report_id)
        WHERE (? IS NULL OR r.voyage_id = ?) AND (? IS NULL OR r.status = ?)
        ORDER BY r.report_date, r.report_id
    """
    return _records(_query(sql, [voyage, voyage, status, status]))


@app.get("/api/reports/{report_id}")
def report(report_id: int) -> dict[str, Any]:
    rows = [r for r in reports() if r["report_id"] == report_id]
    if not rows:
        raise HTTPException(404, f"Report {report_id} not found.")
    return {**rows[0], "findings": findings(report_id=report_id)}


@app.get("/api/findings")
def findings(
    report_id: int | None = None, severity: str | None = None, voyage: str | None = None
) -> list[dict[str, Any]]:
    df = _query(
        """
        SELECT f.finding_id, f.report_id, f.rule_id, f.severity, f.message, f.values_json,
               r.report_date, r.voyage_id
        FROM findings f JOIN noon_reports r USING (report_id)
        WHERE (? IS NULL OR f.report_id = ?) AND (? IS NULL OR f.severity = ?) AND (? IS NULL OR r.voyage_id = ?)
        ORDER BY r.report_date, f.rule_id
    """,
        [report_id, report_id, severity, severity, voyage, voyage],
    )
    out = _records(df)
    for r in out:
        r["values"] = json.loads(r.pop("values_json") or "{}")
        r["rule_name"] = RULES.get(r["rule_id"], r["rule_id"])
    return out


@app.get("/api/data-quality")
def data_quality() -> dict[str, Any]:
    f = _query("SELECT rule_id, severity, count(*) AS n FROM findings GROUP BY 1, 2 ORDER BY n DESC, rule_id")
    s = _query("SELECT status, count(*) AS n FROM noon_reports GROUP BY 1")
    counts = {r["status"]: int(r["n"]) for r in s.to_dict("records")}
    by_rule = [
        {"rule_id": r["rule_id"], "rule_name": RULES[r["rule_id"]], "severity": r["severity"], "count": int(r["n"])}
        for r in f.to_dict("records")
    ]
    return {
        "status_counts": {k: counts.get(k, 0) for k in ("ok", "warning", "error")},
        "by_rule": by_rule,
        "top_rule": by_rule[0] if by_rule else None,
    }


# ---------------------------------------------------------------- voyages


@app.get("/api/voyages")
def voyages() -> list[dict[str, Any]]:
    return _records(_query("SELECT * FROM voyages ORDER BY voyage_id"))


def voyage_summary_data(voyage_id: str) -> dict[str, Any]:
    v = _query("SELECT * FROM voyages WHERE voyage_id = ?", [voyage_id])
    if v.empty:
        raise HTTPException(404, f"Voyage {voyage_id} not found.")
    r = _query(
        """
        SELECT r.*, a.expected_fuel_t, a.excess_pct, a.co2_t FROM noon_reports r
        LEFT JOIN analysis_daily a USING (report_id) WHERE voyage_id = ? ORDER BY report_date
    """,
        [voyage_id],
    )
    valid = r[r["status"] != "error"]
    fuel = float(valid["me_fuel_t"].sum())
    exp = float(valid["expected_fuel_t"].sum())
    dist = float(valid["distance_nm"].sum())
    hrs = float(valid["steaming_hours"].sum())
    open_f = _query(
        """SELECT f.rule_id, count(*) AS n FROM findings f JOIN noon_reports r USING (report_id)
                       WHERE r.voyage_id = ? GROUP BY 1 ORDER BY 1""",
        [voyage_id],
    )
    return {
        **_records(v)[0],
        "report_days": len(r),
        "distance_nm": round(dist, 0),
        "steaming_hours": round(hrs, 1),
        "avg_speed_kn": round(dist / hrs, 2) if hrs else None,
        "me_fuel_t": round(fuel, 1),
        "expected_me_fuel_t": round(exp, 1),
        "excess_pct": round((fuel - exp) / exp * 100, 1) if exp else None,
        "co2_t": round(float(r["co2_t"].sum()), 1),
        "avg_beaufort": round(float(r["beaufort"].mean()), 1),
        "open_findings": {row["rule_id"]: int(row["n"]) for row in open_f.to_dict("records")},
        "days_excluded_for_errors": int((r["status"] == "error").sum()),
    }


@app.get("/api/voyages/{voyage_id}/summary")
def voyage_summary(voyage_id: str) -> dict[str, Any]:
    return voyage_summary_data(voyage_id)


# ---------------------------------------------------------------- export (F9)


@app.get("/api/export/findings.csv")
def export_findings(voyage: str | None = None, severity: str | None = None) -> Response:
    rows = findings(severity=severity, voyage=voyage)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        ["finding_id", "report_id", "report_date", "voyage_id", "rule_id", "rule_name", "severity", "message", "values"]
    )
    for r in rows:
        w.writerow(
            [
                r["finding_id"],
                r["report_id"],
                r["report_date"],
                r["voyage_id"],
                r["rule_id"],
                r["rule_name"],
                r["severity"],
                r["message"],
                json.dumps(r["values"]),
            ]
        )
    name = f"sparks-findings{'-' + voyage if voyage else ''}.csv"
    return Response(
        buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )


def voyage_markdown(s: dict[str, Any]) -> str:
    def v(x: Any, unit: str = "") -> str:
        return "n/a" if x is None else f"{x}{unit}"

    lines = [
        f"# Voyage summary: {s['voyage_id']}",
        "",
        f"Generated by Sparks from {s['report_days']} noon reports. All figures are computed from the data.",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Distance | {v(s['distance_nm'], ' nm')} |",
        f"| Steaming hours | {v(s['steaming_hours'], ' h')} |",
        f"| Average speed | {v(s['avg_speed_kn'], ' kn')} |",
        f"| ME fuel (actual) | {v(s['me_fuel_t'], ' t')} |",
        f"| ME fuel (expected, clean-hull model) | {v(s['expected_me_fuel_t'], ' t')} |",
        f"| Excess vs model | {v(s['excess_pct'], ' %')} |",
        f"| CO2 | {v(s['co2_t'], ' t')} |",
        f"| Average Beaufort | {v(s['avg_beaufort'])} |",
        f"| Days excluded for data errors | {s['days_excluded_for_errors']} |",
        "",
        "## Open findings by rule",
        "",
    ]
    of = s.get("open_findings") or {}
    if of:
        lines += ["| Rule | Name | Count |", "|---|---|---|"]
        lines += [f"| {k} | {RULES.get(k, k)} | {n} |" for k, n in of.items()]
    else:
        lines.append("None.")
    lines += ["", "Check before using: figures exclude days flagged as data errors."]
    return "\n".join(lines) + "\n"


@app.get("/api/standards/svd")
def svd_mapping() -> dict[str, Any]:
    from app.standards import svd

    return {"standard": svd.SVD_VERSION, "fields": svd.mapping_table()}


@app.get("/api/export/svd.xml")
def export_svd(voyage: str | None = None) -> Response:
    from app.standards import svd

    rows = reports(voyage=voyage)
    co2 = {int(r["report_id"]): r["co2_t"] for r in rows if r.get("co2_t") is not None}
    xml = svd.to_xml(rows, ship()["name"], co2)
    name = f"sparks-svd{'-' + voyage if voyage else ''}.xml"
    return Response(
        xml, media_type="application/xml", headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )


@app.get("/api/export/voyages/{voyage_id}.md")
def export_voyage_md(voyage_id: str) -> Response:
    md = voyage_markdown(voyage_summary_data(voyage_id))
    return Response(
        md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="sparks-{voyage_id}.md"'},
    )


# ---------------------------------------------------------------- analysis


def _analysis() -> dict[str, Any]:
    meta = get_meta("analysis")
    if not meta:
        run_analysis()
        meta = get_meta("analysis")
    if not meta:
        raise HTTPException(409, "No analysis available. Load the sample data first.")
    return dict(meta)


@app.get("/api/analysis/performance")
def performance() -> dict[str, Any]:
    meta = _analysis()
    daily = _query("""
        SELECT r.report_id, r.report_date, r.voyage_id, r.leg_status, r.speed_kn, r.me_fuel_t,
               r.steaming_hours, r.beaufort, r.status, a.expected_fuel_t, a.excess_pct,
               a.excess_pct_smoothed, a.is_anomaly, l.labels AS remark_labels
        FROM noon_reports r LEFT JOIN analysis_daily a USING (report_id)
        LEFT JOIN remark_labels l USING (report_id)
        ORDER BY r.report_date, r.report_id
    """)
    segs = meta["trend"]["segments"]
    rows = _records(daily)
    for row in rows:
        row["fouling_trend_pct"] = None
        for s in segs:
            if s["start"] <= row["report_date"] <= s["end"]:
                d0 = pd.Timestamp(rows[0]["report_date"])
                day = (pd.Timestamp(row["report_date"]) - d0).days
                row["fouling_trend_pct"] = round(s["intercept_pct"] + s["slope_pct_per_month"] / 30 * day, 2)
    events = _records(_query("SELECT * FROM events ORDER BY date"))
    return {
        "daily": rows,
        "model": meta["model"],
        "trend": meta["trend"],
        "events": events,
        "fouling_cost": meta["fouling_cost"],
    }


@app.get("/api/analysis/anomalies")
def anomalies(limit: int = 10) -> list[dict[str, Any]]:
    a: list[dict[str, Any]] = _analysis()["anomalies"][:limit]
    labels = dict(_query("SELECT report_id, labels FROM remark_labels").itertuples(index=False, name=None))
    for x in a:
        x["remark_labels"] = labels.get(x["report_id"])
    return a


@app.get("/api/analysis/emissions")
def emissions(group_by: str = Query("day", pattern="^(day|voyage)$")) -> dict[str, Any]:
    meta = _analysis()
    label = meta["aer_label"]
    if group_by == "voyage":
        return {"group_by": "voyage", "rows": meta["voyage_emissions"], "aer_label": label}
    dwt = float(ship()["deadweight_t"])
    df = _query("""
        SELECT r.report_id, r.report_date, r.voyage_id, r.distance_nm, r.status, a.co2_t
        FROM noon_reports r JOIN analysis_daily a USING (report_id) ORDER BY r.report_date, r.report_id
    """)
    df["cumulative_co2_t"] = df["co2_t"].cumsum().round(1)
    df["aer_g_per_dwt_nm"] = (df["co2_t"] * 1e6 / (dwt * df["distance_nm"].where(df["distance_nm"] > 0))).round(2)
    df["co2_t"] = df["co2_t"].round(2)
    return {
        "group_by": "day",
        "rows": _records(df),
        "aer_label": label,
        "total_co2_t": round(float(df["co2_t"].sum()), 1),
    }


@app.get("/api/metrics")
def metrics() -> dict[str, Any]:
    meta = _analysis()
    out: dict[str, Any] = {
        "model_mape_pct": meta["model"]["holdout_mape_pct"],
        "gradient_boosting_mape_pct": meta["model"]["gradient_boosting_mape_pct"],
    }
    gt = _query("SELECT * FROM gt_errors")
    if not gt.empty:
        f = _query("SELECT report_id, rule_id, severity, message FROM findings")
        fs = [
            Finding(report_id=int(r.report_id), rule_id=r.rule_id, severity=r.severity, message=r.message)
            for r in f.itertuples()
        ]
        m = detection_metrics(fs, gt)
        out["validation"] = {
            k: m[k] for k in ("recall", "precision", "true_positives", "flagged_rows", "injected_rows", "per_type")
        }
    cfg = load_config()
    true_slope = cfg["fuel_model"]["fouling_rate_per_day"] * 30 * 100
    main = meta["trend"]["main"]
    if main and not gt.empty:
        est = main["slope_pct_per_month"]
        out["fouling_slope"] = {
            "estimated_pct_per_month": est,
            "true_pct_per_month": round(true_slope, 2),
            "error_pct": round(abs(est - true_slope) / true_slope * 100, 1),
        }
    ev = _query("SELECT * FROM events")
    tru = ev[(ev["type"] == "hull_cleaning") & (ev["source"] == "ground_truth")]
    det = ev[ev["type"] == "detected_change"]
    if not tru.empty and not det.empty:
        dd = (pd.Timestamp(det["date"].iloc[0]) - pd.Timestamp(tru["date"].iloc[0])).days
        out["cleaning_detection"] = {
            "true_date": str(pd.Timestamp(tru["date"].iloc[0]).date()),
            "detected_date": str(pd.Timestamp(det["date"].iloc[0]).date()),
            "error_days": int(dd),
        }
    return out


def _register_llm_routes() -> None:
    try:
        from app.llm.routes import router
    except ImportError:  # LLM module not built yet
        return
    app.include_router(router)


_register_llm_routes()


def _register_realdata_routes() -> None:
    from app.realdata.routes import router, sea_router

    app.include_router(router)
    app.include_router(sea_router)


_register_realdata_routes()
