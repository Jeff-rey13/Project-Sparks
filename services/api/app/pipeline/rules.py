"""F1: rule-based validation of noon reports.

Each rule returns findings with an ID, a severity and a message that quotes the
actual values, so a person can act on it without opening the raw data.
"""

from __future__ import annotations

from typing import Any, Literal

import pandas as pd

from app.pipeline.models import REQUIRED_FIELDS, Finding

RULES: dict[str, str] = {
    "V-001": "Speed consistency",
    "V-002": "Range check",
    "V-003": "Completeness",
    "V-004": "Positivity",
    "V-005": "Duplicate date",
    "V-006": "ROB reconciliation",
    "V-007": "Statistical outlier",
}

SPEED_WARN, SPEED_ERR = 0.05, 0.08
MAX_SPEED_KN, MAX_FUEL_T, MIN_FUEL_T = 17.0, 60.0, 5.0
ROB_TOL_T = 1.0


def _v(x: Any) -> float | None:
    if x is None or (isinstance(x, float) and x != x):
        return None
    return float(x)


def _fmt(x: float | None, nd: int = 1) -> str:
    return "missing" if x is None else f"{x:.{nd}f}"


def validate(df: pd.DataFrame) -> list[Finding]:
    """Run V-001..V-006 over a reports frame (one row per report, any order)."""
    out: list[Finding] = []
    rows = df.sort_values(["report_date", "report_id"]).to_dict("records")

    seen_dates: dict[Any, int] = {}
    dup_ids: set[int] = set()
    for r in rows:
        rid = int(r["report_id"])
        d = r["report_date"]
        if d in seen_dates:
            dup_ids.add(rid)
            out.append(
                Finding(
                    report_id=rid,
                    rule_id="V-005",
                    severity="error",
                    message=f"Second report for {d}: report {seen_dates[d]} already covers this date.",
                    values={"report_date": str(d), "first_report_id": seen_dates[d]},
                )
            )
        else:
            seen_dates[d] = rid

    for r in rows:
        rid = int(r["report_id"])
        text_fields = ("report_date", "voyage_id")
        missing = [f for f in REQUIRED_FIELDS if f not in text_fields and _v(r.get(f)) is None]
        missing += [f for f in text_fields if not r.get(f)]
        if missing:
            out.append(
                Finding(
                    report_id=rid,
                    rule_id="V-003",
                    severity="error",
                    message=f"Required field{'s' if len(missing) > 1 else ''} missing: {', '.join(missing)}.",
                    values={"missing": missing},
                )
            )

        dist, hrs, spd, fuel = (_v(r.get(k)) for k in ("distance_nm", "steaming_hours", "speed_kn", "me_fuel_t"))
        bad_pos = [
            (k, v)
            for k, v in (("distance_nm", dist), ("steaming_hours", hrs), ("me_fuel_t", fuel))
            if v is not None and v <= 0
        ]
        for k, v in bad_pos:
            label = {"distance_nm": "Distance", "steaming_hours": "Steaming hours", "me_fuel_t": "ME fuel"}[k]
            out.append(
                Finding(
                    report_id=rid,
                    rule_id="V-004",
                    severity="error",
                    message=f"{label} is {v:g}, but it must be above zero for a day at sea.",
                    values={k: v},
                )
            )

        if dist and hrs and spd and dist > 0 and hrs > 0 and spd > 0:
            calc = dist / hrs
            dev = abs(calc - spd) / spd
            if dev > SPEED_WARN:
                sev: Literal["error", "warning"] = "error" if dev > SPEED_ERR else "warning"
                out.append(
                    Finding(
                        report_id=rid,
                        rule_id="V-001",
                        severity=sev,
                        message=(
                            f"Reported speed {spd:.1f} kn doesn't match distance ÷ hours "
                            f"({dist:.0f} nm ÷ {hrs:.1f} h = {calc:.1f} kn), {dev:.0%} off."
                        ),
                        values={
                            "speed_kn": spd,
                            "distance_nm": dist,
                            "steaming_hours": hrs,
                            "calculated_speed_kn": round(calc, 2),
                            "deviation_pct": round(dev * 100, 1),
                        },
                    )
                )

        if spd is not None and spd > MAX_SPEED_KN:
            out.append(
                Finding(
                    report_id=rid,
                    rule_id="V-002",
                    severity="error",
                    message=f"Speed {spd:.1f} kn is above the {MAX_SPEED_KN:.0f} kn limit for this ship.",
                    values={"speed_kn": spd, "limit": MAX_SPEED_KN},
                )
            )
        if fuel is not None and fuel > 0 and hrs and hrs > 0:
            per_day = fuel * 24 / hrs
            if per_day > MAX_FUEL_T or per_day < MIN_FUEL_T:
                side = "above" if per_day > MAX_FUEL_T else "below"
                lim = MAX_FUEL_T if per_day > MAX_FUEL_T else MIN_FUEL_T
                out.append(
                    Finding(
                        report_id=rid,
                        rule_id="V-002",
                        severity="error",
                        message=(
                            f"ME fuel {fuel:.1f} t in {hrs:.1f} h is {per_day:.1f} t/day, "
                            f"{side} the {lim:.0f} t/day range limit. Possible decimal slip."
                        ),
                        values={
                            "me_fuel_t": fuel,
                            "steaming_hours": hrs,
                            "fuel_t_per_day": round(per_day, 1),
                            "limit": lim,
                        },
                    )
                )

    out += _rob_checks(rows, dup_ids)
    return out


def _rob_checks(rows: list[dict[str, Any]], dup_ids: set[int]) -> list[Finding]:
    """V-006. A report is compared with the previous day's report. If yesterday's
    ROB was itself wrong but today reconciles with the day before yesterday, only
    yesterday is flagged (so one typo doesn't create two findings)."""
    out: list[Finding] = []
    seq = [r for r in rows if int(r["report_id"]) not in dup_ids]
    failed: set[int] = set()

    def cons(r: dict[str, Any]) -> float | None:
        me, ae = _v(r.get("me_fuel_t")), _v(r.get("ae_fuel_t"))
        if me is None or ae is None:
            return None
        return me + ae

    def gap(a: dict[str, Any], b: dict[str, Any]) -> int:
        return int((pd.Timestamp(b["report_date"]) - pd.Timestamp(a["report_date"])).days)

    for i in range(1, len(seq)):
        cur, prev = seq[i], seq[i - 1]
        rob, rob_prev, c = _v(cur.get("rob_t")), _v(prev.get("rob_t")), cons(cur)
        if gap(prev, cur) != 1 or rob is None or rob_prev is None or c is None:
            continue
        bunk = _v(cur.get("bunkers_received_t")) or 0.0
        expected = rob_prev - c + bunk
        if abs(rob - expected) <= ROB_TOL_T:
            continue
        if int(prev["report_id"]) in failed and i >= 2:
            pp = seq[i - 2]
            rob_pp, c_prev = _v(pp.get("rob_t")), cons(prev)
            if rob_pp is not None and c_prev is not None and gap(pp, cur) == 2:
                bunk_prev = _v(prev.get("bunkers_received_t")) or 0.0
                if abs(rob - (rob_pp - c_prev - c + bunk + bunk_prev)) <= ROB_TOL_T:
                    continue
        failed.add(int(cur["report_id"]))
        me = _v(cur.get("me_fuel_t")) or 0.0
        ae = _v(cur.get("ae_fuel_t")) or 0.0
        out.append(
            Finding(
                report_id=int(cur["report_id"]),
                rule_id="V-006",
                severity="warning",
                message=(
                    f"ROB {rob:.1f} t doesn't reconcile: yesterday {rob_prev:.1f} t − ME {me:.1f} t − "
                    f"AE {ae:.1f} t + bunkers {bunk:.1f} t = {expected:.1f} t "
                    f"({rob - expected:+.1f} t difference)."
                ),
                values={
                    "rob_t": rob,
                    "rob_yesterday_t": rob_prev,
                    "me_fuel_t": me,
                    "ae_fuel_t": ae,
                    "bunkers_received_t": bunk,
                    "expected_rob_t": round(expected, 1),
                    "difference_t": round(rob - expected, 1),
                },
            )
        )
    return out


def row_status(findings: list[Finding], report_ids: list[int]) -> dict[int, str]:
    status = dict.fromkeys(report_ids, "ok")
    for f in findings:
        if f.severity == "error":
            status[f.report_id] = "error"
        elif status.get(f.report_id) == "ok":
            status[f.report_id] = "warning"
    return status


def detection_metrics(findings: list[Finding], gt_errors: pd.DataFrame) -> dict[str, Any]:
    """Row-level recall/precision of V-001..V-006 against injected errors."""
    flagged = {f.report_id for f in findings if f.rule_id != "V-007"}
    truth = set(gt_errors["report_id"].astype(int))
    tp = len(flagged & truth)
    per_type = {
        str(t): {"injected": len(g), "detected": int(g["report_id"].astype(int).isin(flagged).sum())}
        for t, g in gt_errors.groupby("error_id")
    }
    return {
        "recall": tp / len(truth) if truth else 1.0,
        "precision": tp / len(flagged) if flagged else 1.0,
        "true_positives": tp,
        "flagged_rows": len(flagged),
        "injected_rows": len(truth),
        "false_positive_ids": sorted(flagged - truth),
        "missed_ids": sorted(truth - flagged),
        "per_type": per_type,
    }
