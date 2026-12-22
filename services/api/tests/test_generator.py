import pandas as pd

from app.data.generator import REPORT_COLUMNS, generate
from app.data.text import CAUSES, STYLES


def test_same_seed_same_output(generated):
    again = generate(seed=42)
    pd.testing.assert_frame_equal(generated.reports, again.reports)
    assert generated.emails == again.emails


def test_different_seed_differs(generated):
    assert not generate(seed=7).reports["me_fuel_t"].equals(generated.reports["me_fuel_t"])


def test_schema_and_shape(generated):
    assert list(generated.reports.columns) == REPORT_COLUMNS
    assert 6 <= len(generated.voyages) <= 8
    assert set(generated.reports["leg_status"]) == {"laden", "ballast"}


def test_fuel_calibration_14kn_laden():
    from app.data.generator import fuel_terms, load_config

    base = fuel_terms(load_config(), 14.0, True, 3, 0.0)["base"]
    assert 28 <= base <= 32


def test_error_rate_and_types(generated):
    rate = len(generated.errors) / len(generated.reports)
    assert 0.03 <= rate <= 0.09
    assert set(generated.errors["error_id"]) == {"E-DEC", "E-SPD", "E-MISS", "E-NEG", "E-DUP", "E-ROB"}


def test_events(generated):
    ev = generated.events
    assert (ev["type"] == "hull_cleaning").sum() == 1
    assert (ev["type"] == "storm").sum() == 1
    storm_days = generated.truth[generated.truth["in_storm"]]
    assert 3 <= len(storm_days) <= 4


def test_every_report_has_email_in_known_style(generated):
    assert set(generated.emails) == set(generated.reports["report_id"])
    assert set(generated.email_styles.values()) == set(STYLES)


def test_email_contains_reported_numbers(generated):
    row = generated.reports.iloc[5]
    body = generated.emails[int(row["report_id"])]
    assert f"{row['me_fuel_t']:.1f}" in body
    assert f"{row['distance_nm']:.0f}" in body


def test_remark_labels_valid_and_causal(generated):
    labels = generated.remarks["labels"].str.split(";").explode()
    assert set(labels) <= set(CAUSES)
    t = generated.truth
    engine = t[t["labels"].str.contains("engine")]
    assert (engine["cause_fuel_factor"] > 1.05).all()
