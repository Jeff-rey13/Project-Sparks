"""Router rules, checked on questions written separately from the L6 eval set."""

import pytest

from app.llm.router import route


@pytest.mark.parametrize(
    "q,tool",
    [
        ("Show me any typos or impossible values in the reports", "get_findings"),
        ("Is the remaining-on-board figure reconciling day to day? Any ROB mismatch?", "get_findings"),
        ("Did the master mention waiting at anchorage?", "get_remarks"),
        ("Has hull performance degraded since drydock?", "get_performance_trend"),
        ("How much is the fouling costing us in USD?", "get_fouling_cost"),
        ("How much extra fuel did the dirty hull burn?", "get_fouling_cost"),
        ("What were total CO2 emissions?", "get_emissions"),
        ("What does laden mean?", "search_docs"),
        ("What is the procedure if a noon report is late?", "search_docs"),
        ("How many voyages are in the data?", "list_voyages"),
    ],
)
def test_routes_new_questions(q, tool):
    assert tool in [c[0] for c in route(q)]


def test_dates_and_voyages_get_arguments():
    calls = dict(route("Why was speed low on 2026-08-14?"))
    assert calls["explain_day"] == {"date": "2026-08-14"}
    assert dict(route("Summarise v4"))["get_voyage_summary"] == {"voyage_id": "V04"}
    assert dict(route("Compare V2 with V7"))["compare_voyages"] == {"voyage_ids": ["V02", "V07"]}
    assert "good_weather_performance" in dict(route("Did V03 meet the speed warranty?"))


def test_no_route_for_vague_or_unrelated():
    assert route("Write me a poem") == []
    assert len(route("Tell me everything about errors, remarks, fouling, cost and CO2")) <= 3


def test_price_without_hull_context_is_not_routed():
    assert route("What's the price of oil today?") == []


def test_l4_evidence_rules():
    from app.llm.jobs.investigate import apply_evidence_rules, rule_cause

    assert rule_cause({"status": "error", "beaufort": 2, "remark_labels": ["slow_steaming"]})[0] == "data_error"
    assert rule_cause({"status": "ok", "beaufort": 3, "remark_labels": ["none"]})[0] == "hull_fouling"
    assert rule_cause({"status": "ok", "beaufort": 6, "remark_labels": ["none"]}) is None  # weather plausible
    assert rule_cause({"status": "warning", "beaufort": 3, "remark_labels": ["none"]}) is None
    assert rule_cause({"status": "ok", "beaufort": 3, "remark_labels": ["engine"]}) is None
    v = {
        "top_cause": "engine_operational",
        "causes": [{"cause": "engine_operational"}, {"cause": "data_error"}, {"cause": "weather"}],
    }
    out = apply_evidence_rules(v, {"status": "error"})
    assert out["top_cause"] == "data_error" and out["causes"][0]["cause"] == "data_error"
    assert out["model_top_cause"] == "engine_operational"
