"""Sea conditions, the noon-report weather check, the claim memo checks and the real-ship routing (D28).

No network: Open-Meteo is replaced by a fake getter that returns fixed hourly series.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from app.llm.jobs import claim
from app.llm.router import route, what_if_terms
from app.realdata import clause, facts, sea


def _fake(wind_kn: float, hs_m: float | None, *, wave_error: bool = False, calls: list[str] | None = None) -> sea.Get:
    def get(url: str, params: dict[str, Any]) -> dict[str, Any]:
        if calls is not None:
            calls.append(url)
        if url == sea.GEOCODE:
            name = params["name"]
            return {"results": [{"name": name, "country": "Testland", "latitude": 55.0, "longitude": 11.0}]}
        start, end = date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"])
        days = (end - start).days + 1
        times = [f"{(start + timedelta(days=h // 24)).isoformat()}T{h % 24:02d}:00" for h in range(24 * days)]
        base = {"latitude": params["latitude"], "longitude": params["longitude"]}
        if url == sea.MARINE and "wave_height" in params["hourly"]:
            if wave_error and params.get("models") == "ewam":
                return {"error": True, "reason": "No data is available for this location"}
            return {**base, "hourly": {"time": times, "wave_height": [hs_m] * len(times)}}
        if url == sea.MARINE:
            n = len(times)
            return {
                **base,
                "hourly": {"time": times, "ocean_current_velocity": [1.852] * n, "ocean_current_direction": [90] * n},
            }
        n = len(times)
        return {
            **base,
            "hourly": {
                "time": times,
                "wind_speed_10m": [wind_kn] * n,
                "wind_direction_10m": [200] * n,
                "wind_gusts_10m": [wind_kn + 5] * n,
            },
        }

    return get


def test_sea_area_is_found_without_the_geocoder() -> None:
    calls: list[str] = []
    r = sea.sea_conditions("the Kattegat", get=_fake(10, 0.5, calls=calls))
    assert r["place_kind"] == "sea area"
    assert sea.GEOCODE not in calls


def test_past_day_gives_beaufort_waves_current_and_good_weather() -> None:
    r = sea.sea_conditions("Great Belt", day="2025-03-01", get=_fake(10, 0.5))
    first = r["conditions"][0]
    assert first["beaufort"] == 3
    assert first["current_kn"] == 1.0
    assert first["good_weather_under_clause_29"] is True
    assert len(r["conditions"]) == 8  # every 3 hours
    assert "Not for navigation" in r["note"]


def test_rough_sea_is_not_good_weather() -> None:
    r = sea.sea_conditions("Skagerrak", day="2025-03-01", get=_fake(10, 2.0))
    assert r["conditions"][0]["good_weather_under_clause_29"] is False


def test_waves_fall_back_to_global_model_outside_europe() -> None:
    r = sea.sea_conditions(lat=1.2, lon=103.8, day="2025-03-01", get=_fake(10, 0.5, wave_error=True))
    assert r["sources"]["wave_model"] == "Open-Meteo best wave model"


def test_bad_place_and_future_date_are_errors_not_exceptions() -> None:
    def nothing(url: str, params: dict[str, Any]) -> dict[str, Any]:
        return {}

    assert "error" in sea.sea_conditions("Nowhere at all", get=nothing)
    assert "error" in sea.sea_conditions("Kattegat", day="2999-01-01", get=_fake(10, 0.5))


def test_overstated_noon_weather_is_flagged_with_claim_impact() -> None:
    r = sea.check_reported_weather(
        55.0, 11.0, "2025-03-01", reported_beaufort=6, reported_wave_m=2.5, get=_fake(8, 0.4)
    )
    assert r["beaufort_check"] == "reported worse than the model"
    assert r["wave_check"] == "reported worse than the model"
    assert r["good_weather_day_in_model"] is True
    assert "model would count it" in r["claim_impact"]


def test_matching_noon_weather_is_consistent() -> None:
    r = sea.check_reported_weather(
        55.0, 11.0, "2025-03-01", reported_beaufort=3, reported_wave_m=0.5, get=_fake(9, 0.4)
    )
    assert r["beaufort_check"] == r["wave_check"] == "consistent with the model"
    assert "claim_impact" not in r


# ---------------------------------------------------------------- claim memo checks


def _row(n: int, verdict: str, robust: bool = True, speed: float | None = 14.0) -> dict[str, Any]:
    row: dict[str, Any] = {
        "passage": n,
        "median_speed_kn": 14.0 if speed else 8.0,
        "verdict": facts.VERDICT_TEXT[verdict],
        "good_weather_days": 2 if speed else 0,
        "good_weather_days_if_straits_break_a_day": 1 if speed else 0,
        "good_weather_speed_kn": speed,
        "speed_through_water_kn": speed,
        "good_weather_speed_second_opinion_weather_kn": speed,
        "time_lost_h": None,
    }
    if verdict in facts.ASSESSED:
        row["verdict_holds_under_all_checks"] = robust
    return row


TERMS = clause.terms()


def test_all_slow_steaming_ship_gets_its_own_verdict_line() -> None:
    inp = facts.claim_input_from("SHIP-X", TERMS, [_row(1, "not_assessable_slow_steaming", speed=None)])
    assert "slow steaming" in inp["verdict_line"]


def _memo(inp: dict[str, Any], evidence: str, objections: str) -> str:
    return (
        f"{inp['verdict_line']}\n\nEvidence\n{evidence}\n\nOwners' likely objections\n{objections}\n\n"
        "Uncertainty\n- Weather is model data.\n"
    )


def test_memo_that_hides_slow_steaming_fails_the_checks() -> None:
    inp = facts.claim_input_from(
        "SHIP-X", TERMS, [_row(1, "meets_warranty"), _row(2, "not_assessable_slow_steaming", speed=None)]
    )
    bad = _memo(
        inp, "Passage 1 meets the warranty at 14.0 kn. Passage 2 had no good-weather day.", "- None found in the data."
    )
    c = claim.checks(bad, inp)
    assert not c["objections_from_data"] and not c["reasons_correct"] and not c["all_ok"]
    good = _memo(
        inp,
        "Passage 1 meets the warranty at 14.0 kn. Passage 2 not assessed: median speed suggests slow steaming on orders.",
        "- Passage 2: median speed 8.0 kn suggests slow steaming on charterers' orders (Clause 29.3).",
    )
    c = claim.checks(good, inp)
    assert c["objections_from_data"] and c["reasons_correct"]


# ---------------------------------------------------------------- routing


@pytest.mark.parametrize(
    ("question", "tool"),
    [
        ("How did SHIP-C do against the warranty?", "get_real_ship_assessment"),
        ("Why did ship D passage 3 get its verdict?", "explain_real_passage"),
        ("Which real ships do you track?", "get_real_ships"),
        ("Was the weather in the noon report on 2026-06-05 correct?", "check_report_weather"),
        ("What is the weather in the Kattegat right now?", "sea_conditions"),
        ("What if the warranty for SHIP-C were 14 knots?", "what_if_real"),
    ],
)
def test_router_sends_real_ship_and_sea_questions_to_the_right_tool(question: str, tool: str) -> None:
    assert route(question)[0][0] == tool


def test_plural_ships_is_not_a_ship_code() -> None:
    assert all(c[0] != "get_real_ship_assessment" for c in route("Which real ships do you track?"))


def test_what_if_terms_are_read_from_the_question() -> None:
    assert what_if_terms("what if Beaufort 5 and 2 m waves at 14.5 knots") == {
        "max_beaufort": 5,
        "max_wave_m": 2.0,
        "warranted_kn": 14.5,
    }


# ---------------------------------------------------------------- Phase 5 labels (D29)


def _square_land(tmp_path: Any) -> Any:
    from app.realdata import labels

    f = tmp_path / "land.json"
    f.write_text('{"rings": [[[10.0, 55.0], [11.0, 55.0], [11.0, 56.0], [10.0, 56.0]]]}', encoding="utf-8")
    return labels.Land(f)


def test_point_in_land_and_distance_to_shore(tmp_path: Any) -> None:
    land = _square_land(tmp_path)
    assert land.contains(10.5, 55.5)
    assert not land.contains(11.5, 55.5)
    # 0.1 degree east of the square at 55.5N is about 6.3 km of water
    d = land.distance_to_land(55.5, 11.1, 270, 20)
    assert d is not None and 5.5 <= d <= 7.0
    assert land.distance_to_land(55.5, 11.1, 90, 20) is None


def test_labels_need_enough_reports_and_score_counts_agreement() -> None:
    import pandas as pd

    from app.realdata import labels

    base = pd.DataFrame(
        {
            "ship": ["SHIP-T"] * 3,
            "hour": pd.to_datetime(["2026-06-01 00:00", "2026-06-01 01:00", "2026-06-01 02:00"]),
            "status": ["assessable", "not_steaming", "strait"],
            "bf": [3.0, 2.0, 5.0],
        }
    )
    ev_ais = base[["ship", "hour"]].assign(
        pings=[40, 40, 2],
        nav_status=["Under way using engine", "Moored", "Under way using engine"],
        position_speed_kn=[14.0, 0.1, None],
    )
    ev_coast = base[["ship", "hour"]].assign(
        land_port=[False, True, True], land_starboard=[False, True, True], width_km=[None, 2.0, 12.0]
    )
    ev_wind = base[["ship", "hour"]].assign(
        station=["x", "x", None], station_name="s", station_km=[5.0, 5.0, None], obs_wind_kn=[9.0, 4.0, None]
    )
    df = labels.label(base, ev_ais, ev_coast, ev_wind)
    assert df["label_under_way"].tolist() == ["yes", "no", "insufficient"]
    assert df["label_wind_ok"].tolist() == ["yes", "yes", "unknown"]
    s = labels.score(df)
    assert s["under_way"]["agreement"] == 1.0
    assert s["wind"]["hours"] == 2
