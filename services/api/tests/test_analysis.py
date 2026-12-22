import pandas as pd
import pytest

from app.analysis.emissions import CF, co2_t, daily_emissions
from app.analysis.performance import analyse
from app.data.generator import generate
from app.pipeline.rules import row_status, validate


def _analyse(seed: int):
    g = generate(seed=seed)
    rep = g.reports.copy()
    rep["status"] = rep["report_id"].map(row_status(validate(rep), list(rep["report_id"])))
    labels = {int(r): set(lab.split(";")) for r, lab in zip(g.remarks.report_id, g.remarks.labels, strict=True)}
    return g, analyse(rep, labels)


@pytest.fixture(scope="module")
def seed42():
    return _analyse(42)


def test_model_mape(seed42):
    _, res = seed42
    assert res.model["holdout_mape_pct"] <= 5.0


def test_fouling_slope_within_25pct(seed42):
    g, res = seed42
    true = g.config["fuel_model"]["fouling_rate_per_day"] * 30 * 100
    est = res.trend["main"]["slope_pct_per_month"]
    assert abs(est - true) / true <= 0.25


def test_cleaning_detected_within_3_days(seed42):
    g, res = seed42
    truth = pd.Timestamp(g.events.loc[g.events.type == "hull_cleaning", "date"].iloc[0])
    det = pd.Timestamp(next(e["date"] for e in res.events if e["type"] == "detected_change"))
    assert abs((det - truth).days) <= 3


def test_cleaning_detection_robust_across_seeds():
    hits = 0
    for s in range(1, 9):
        g, res = _analyse(s)
        truth = pd.Timestamp(g.events.loc[g.events.type == "hull_cleaning", "date"].iloc[0])
        det = [pd.Timestamp(e["date"]) for e in res.events if e["type"] == "detected_change"]
        hits += bool(det) and abs((det[0] - truth).days) <= 3
    assert hits >= 7


def test_weather_coefficient_learned(seed42):
    _, res = seed42
    assert 0.012 <= res.model["weather_coeff"] <= 0.028


def test_engine_days_are_flagged(seed42):
    g, res = seed42
    engine = set(g.remarks[g.remarks.labels.str.contains("engine")].report_id)
    flagged = set(res.anomalies.report_id) | set(res.v007.report_id)
    if engine:
        assert engine & flagged


def test_anomaly_reasons_are_plain_language(seed42):
    _, res = seed42
    assert all(r.endswith(".") and len(r) < 120 for r in res.anomalies["reason"])


def test_co2_factors():
    assert co2_t(10, "VLSFO") == pytest.approx(31.51)
    assert CF["HFO"] == 3.114 and CF["MGO"] == 3.206


def test_daily_emissions_aer():
    df = pd.DataFrame([{"me_fuel_t": 28.0, "ae_fuel_t": 2.0, "fuel_type": "VLSFO", "distance_nm": 300.0}])
    out = daily_emissions(df, 58000)
    assert out["co2_t"].iloc[0] == pytest.approx(30 * 3.151)
    assert out["aer_g_per_dwt_nm"].iloc[0] == pytest.approx(30 * 3.151 * 1e6 / (58000 * 300))
