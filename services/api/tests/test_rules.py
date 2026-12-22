from datetime import date, timedelta

import pandas as pd
import pytest

from app.data.generator import generate
from app.pipeline.rules import detection_metrics, row_status, validate


def _row(i: int, **kw):
    base = {
        "report_id": i,
        "report_date": date(2026, 6, 1) + timedelta(days=i - 1),
        "voyage_id": "V01",
        "leg_status": "laden",
        "lat": 1.0,
        "lon": 104.0,
        "distance_nm": 312.0,
        "steaming_hours": 24.0,
        "speed_kn": 13.0,
        "me_fuel_t": 28.0,
        "ae_fuel_t": 2.0,
        "fuel_type": "VLSFO",
        "rob_t": 1000.0 - 30.0 * (i - 1),
        "bunkers_received_t": 0.0,
        "beaufort": 4,
    }
    base.update(kw)
    return base


def _rules(rows):
    return {(f.report_id, f.rule_id, f.severity) for f in validate(pd.DataFrame(rows))}


def test_clean_rows_have_no_findings():
    assert _rules([_row(i) for i in range(1, 6)]) == set()


@pytest.mark.parametrize(("speed", "sev"), [(13.8, "warning"), (14.5, "error"), (11.5, "error")])
def test_v001_speed_consistency(speed, sev):
    assert (2, "V-001", sev) in _rules([_row(1), _row(2, speed_kn=speed)])


def test_v001_within_tolerance():
    assert not any(r[1] == "V-001" for r in _rules([_row(1, speed_kn=13.4)]))


def test_v002_decimal_slip_and_speed_limit():
    rules = _rules([_row(1, me_fuel_t=280.0, rob_t=1000.0), _row(2, speed_kn=18.0, distance_nm=432.0)])
    assert (1, "V-002", "error") in rules
    assert (2, "V-002", "error") in rules


def test_v002_low_fuel():
    assert (1, "V-002", "error") in _rules([_row(1, me_fuel_t=3.0)])


def test_v003_missing():
    findings = validate(pd.DataFrame([_row(1, rob_t=None)]))
    f = next(x for x in findings if x.rule_id == "V-003")
    assert "rob_t" in f.message


def test_v004_non_positive():
    assert (1, "V-004", "error") in _rules([_row(1, distance_nm=0.0)])
    assert (1, "V-004", "error") in _rules([_row(1, me_fuel_t=-28.0)])


def test_v005_duplicate_flags_second_only():
    rows = [_row(1), _row(2, report_date=date(2026, 6, 1))]
    rules = _rules(rows)
    assert (2, "V-005", "error") in rules
    assert not any(r[0] == 1 and r[1] == "V-005" for r in rules)


def test_v006_rob_mismatch_and_message_values():
    rows = [_row(1), _row(2, rob_t=900.0)]
    f = next(x for x in validate(pd.DataFrame(rows)) if x.rule_id == "V-006")
    assert f.report_id == 2 and f.severity == "warning"
    assert "970.0" in f.message and f.values["expected_rob_t"] == 970.0


def test_v006_single_typo_flags_one_row():
    rows = [_row(1), _row(2, rob_t=930.0), _row(3)]
    assert {r for r in _rules(rows) if r[1] == "V-006"} == {(2, "V-006", "warning")}


def test_v006_respects_bunkers():
    rows = [_row(1), _row(2, rob_t=1870.0, bunkers_received_t=900.0)]
    assert _rules(rows) == set()


def test_v006_skips_gaps():
    rows = [_row(1), _row(5, rob_t=500.0)]
    assert _rules(rows) == set()


def test_row_status():
    rows = [_row(1), _row(2, rob_t=900.0), _row(3, distance_nm=0.0, rob_t=910.0)]
    f = validate(pd.DataFrame(rows))
    s = row_status(f, [1, 2, 3])
    assert s[1] == "ok" and s[2] == "warning" and s[3] == "error"


def test_recall_precision_meet_targets_over_seeds():
    tp = inj = flagged = 0
    for seed in range(1, 11):
        g = generate(seed=seed)
        m = detection_metrics(validate(g.reports), g.errors)
        tp, inj, flagged = tp + m["true_positives"], inj + m["injected_rows"], flagged + m["flagged_rows"]
    assert tp / inj >= 0.95
    assert tp / flagged >= 0.90
