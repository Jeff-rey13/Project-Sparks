"""Run F3 + F4 over the stored dataset and persist results."""

from __future__ import annotations

import json
import os
from typing import Any

import numpy as np
import pandas as pd

from app import db
from app.analysis.emissions import AER_LABEL, by_voyage, daily_emissions
from app.analysis.performance import analyse
from app.data.generator import load_config

FUEL_PRICE_USD_PER_T = float(os.environ.get("FUEL_PRICE_USD_PER_T", load_config()["fuel_price_usd_per_t"]))


def ship() -> dict[str, Any]:
    cfg: dict[str, Any] = load_config()["ship"]
    return cfg


def load_reports(cur: Any) -> pd.DataFrame:
    df: pd.DataFrame = cur.execute("SELECT * FROM noon_reports ORDER BY report_date, report_id").df()
    return df


def remark_label_map(cur: Any) -> dict[int, set[str]]:
    rows = cur.execute("SELECT report_id, labels FROM remark_labels").fetchall()
    return {int(r): set(str(lab).split(";")) for r, lab in rows if lab}


def run_analysis() -> dict[str, Any]:
    from app.pipeline.ingest import _write_findings, refresh_status

    with db.cursor() as cur:
        reports = load_reports(cur)
        if reports.empty:
            return {"status": "no data"}
        labels = remark_label_map(cur)
        cur.execute("DELETE FROM findings WHERE rule_id = 'V-007'")
        refresh_status(cur)
        reports = load_reports(cur)
        try:
            res = analyse(reports, labels)
        except ValueError as exc:
            return {"status": "skipped", "reason": str(exc)}

        dwt = float(ship()["deadweight_t"])
        em = daily_emissions(reports, dwt)
        d = res.daily.set_index("report_id")
        out = em[["report_id", "co2_t"]].copy()
        out["expected_fuel_t"] = out["report_id"].map(d["expected_fuel_t"])
        out["excess_pct"] = out["report_id"].map(d["excess_pct"])
        out["excess_pct_smoothed"] = out["report_id"].map(d["excess_pct_smoothed"])
        out["anomaly_score"] = out["report_id"].map(d["anomaly_score"])
        out["is_anomaly"] = out["report_id"].map(d["is_anomaly"]).fillna(False).astype(bool)
        out = out[
            [
                "report_id",
                "expected_fuel_t",
                "excess_pct",
                "excess_pct_smoothed",
                "co2_t",
                "anomaly_score",
                "is_anomaly",
            ]
        ]
        cur.execute("DELETE FROM analysis_daily")
        cur.register("ad", out)
        cur.execute("INSERT INTO analysis_daily SELECT * FROM ad")
        cur.unregister("ad")

        from app.pipeline.models import Finding

        v007 = [
            Finding(
                report_id=int(r["report_id"]),
                rule_id="V-007",
                severity="warning",
                message=(
                    f"Fuel {r['fuel_24h']:.1f} t/day is {r['excess_pct']:+.0f}% vs expected "
                    f"{r['expected_24h']:.1f} t/day, far outside the usual day-to-day spread "
                    f"(local trend {r['excess_pct_smoothed']:+.0f}%)."
                ),
                values={
                    "fuel_t_per_day": round(float(r["fuel_24h"]), 1),
                    "expected_t_per_day": round(float(r["expected_24h"]), 1),
                    "excess_pct": round(float(r["excess_pct"]), 1),
                    "local_trend_pct": round(float(r["excess_pct_smoothed"]), 1),
                },
            )
            for r in res.v007.to_dict("records")
        ]
        _write_findings(cur, v007)
        refresh_status(cur)

        cur.execute("DELETE FROM events WHERE source = 'detected'")
        nid = (cur.execute("SELECT coalesce(max(event_id), 0) FROM events").fetchone() or (0,))[0]
        for i, e in enumerate(res.events):
            cur.execute("INSERT INTO events VALUES (?, ?, ?, ?)", [nid + i + 1, e["date"], e["type"], e["source"]])

        cost = fouling_cost(res.daily, res.events)
        anomalies = [
            {
                "report_id": int(a["report_id"]),
                "date": str(pd.Timestamp(a["report_date"]).date()),
                "voyage_id": a["voyage_id"],
                "excess_pct": round(float(a["excess_pct"]), 1),
                "beaufort": int(a["beaufort"]),
                "speed_kn": float(a["speed_kn"]),
                "score": round(float(a["anomaly_score"]), 3),
                "reason": a["reason"],
            }
            for a in res.anomalies.to_dict("records")
        ]
        meta = {
            "model": res.model,
            "trend": res.trend,
            "events": res.events,
            "fouling_cost": cost,
            "anomalies": anomalies,
            "voyage_emissions": by_voyage(em, dwt),
            "aer_label": AER_LABEL,
            "fuel_price_usd_per_t": FUEL_PRICE_USD_PER_T,
        }
        set_meta(cur, "analysis", meta)
    return {
        "status": "ok",
        "model_mape_pct": res.model["holdout_mape_pct"],
        "detected_events": res.events,
        "v007": len(v007),
    }


def fouling_cost(daily: pd.DataFrame, events: list[dict[str, Any]]) -> dict[str, Any]:
    """Excess fuel attributed to fouling = expected fuel x fouling-trend %, per period."""
    df = daily.copy()
    trend = df["fouling_trend_pct"].clip(lower=0).fillna(0) / 100
    df["fouling_excess_t"] = df["expected_fuel_t"] * trend
    clean = next((e["date"] for e in events if e["type"] == "detected_change"), None)

    def period(sel: pd.Series) -> dict[str, Any]:
        t = float(df.loc[sel, "fouling_excess_t"].sum())
        return {
            "excess_fuel_t": round(t, 1),
            "excess_cost_usd": round(t * FUEL_PRICE_USD_PER_T, 0),
            "excess_co2_t": round(t * 3.151, 1),
            "days": int(sel.sum()),
        }

    since = df["report_date"] > pd.Timestamp(clean) if clean else pd.Series(True, index=df.index)
    before = ~since if clean else pd.Series(False, index=df.index)
    return {
        "since_last_cleaning": period(since),
        "before_last_cleaning": period(before),
        "last_cleaning_date": clean,
        "fuel_price_usd_per_t": FUEL_PRICE_USD_PER_T,
        "price_note": "Fuel price is an assumption from config, not a market quote.",
    }


def set_meta(cur: Any, key: str, value: Any) -> None:
    cur.execute("DELETE FROM analysis_meta WHERE key = ?", [key])
    cur.execute("INSERT INTO analysis_meta VALUES (?, ?)", [key, json.dumps(value, default=_json)])


def get_meta(key: str) -> Any:
    with db.cursor() as cur:
        row = cur.execute("SELECT value_json FROM analysis_meta WHERE key = ?", [key]).fetchone()
    return json.loads(row[0]) if row else None


def _json(o: Any) -> Any:
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (pd.Timestamp,)):
        return str(o.date())
    return str(o)
