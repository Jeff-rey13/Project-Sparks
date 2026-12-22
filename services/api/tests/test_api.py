def test_health(client):
    r = client.get("/api/health").json()
    assert r["api"] == "ok" and r["reports"] > 0
    assert "running" in r["llm"]


def test_reports_and_filters(client):
    all_ = client.get("/api/reports").json()
    errs = client.get("/api/reports?status=error").json()
    v1 = client.get("/api/reports?voyage=V01").json()
    assert len(all_) > 90
    assert errs and all(r["status"] == "error" for r in errs)
    assert v1 and all(r["voyage_id"] == "V01" for r in v1)


def test_findings_have_values(client):
    f = client.get("/api/findings?severity=error").json()
    assert f and all(x["values"] is not None and x["message"] for x in f)


def test_metrics_targets(client):
    m = client.get("/api/metrics").json()
    assert m["validation"]["recall"] >= 0.95
    assert m["validation"]["precision"] >= 0.90
    assert m["model_mape_pct"] <= 5
    assert m["fouling_slope"]["error_pct"] <= 25
    assert abs(m["cleaning_detection"]["error_days"]) <= 3


def test_voyage_summary(client):
    s = client.get("/api/voyages/V01/summary").json()
    assert s["distance_nm"] > 0 and s["co2_t"] > 0
    assert client.get("/api/voyages/V99/summary").status_code == 404


def test_emissions_label(client):
    e = client.get("/api/analysis/emissions?group_by=voyage").json()
    assert e["aer_label"] == "Indicative only, not an official CII rating."
    assert len(e["rows"]) >= 6


def test_performance_payload(client):
    p = client.get("/api/analysis/performance").json()
    assert p["daily"] and p["model"]["type"] == "ridge_cube_law"
    assert any(e["type"] == "detected_change" for e in p["events"])


def test_upload_rejects_non_csv(client):
    r = client.post("/api/data/upload", files={"file": ("x.txt", b"hello", "text/plain")})
    assert r.status_code == 400


def test_export_findings_csv(client):
    r = client.get("/api/export/findings.csv")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    lines = r.text.strip().splitlines()
    assert lines[0].startswith("finding_id,report_id")
    assert len(lines) - 1 == len(client.get("/api/findings").json())


def test_export_voyage_markdown(client):
    vid = client.get("/api/voyages").json()[0]["voyage_id"]
    r = client.get(f"/api/export/voyages/{vid}.md")
    assert r.status_code == 200
    s = client.get(f"/api/voyages/{vid}/summary").json()
    assert f"# Voyage summary: {vid}" in r.text
    assert f"{s['me_fuel_t']} t" in r.text
    assert client.get("/api/export/voyages/NOPE.md").status_code == 404


def test_data_schema(client):
    s = client.get("/api/data/schema").json()
    assert "report_date" in s["columns"] and "report_id" not in s["columns"]
    assert set(s["required"]) <= set(s["columns"])
    assert s["max_mb"] == 5


def test_official_run_rule():
    """Headline eval scores come only from the shipped model + active prompt on the full set."""
    from app.llm import prompts
    from app.llm.providers import ollama
    from app.llm.routes import _is_official

    base = {"job": "L1", "model": ollama.LLM_MODEL, "prompt_version": prompts.active_version("parser"), "limit": None}
    assert _is_official(base)
    assert not _is_official({**base, "limit": 10})  # quick check
    assert not _is_official({**base, "model": "some-other-model"})  # model comparison
    assert not _is_official({**base, "prompt_version": "rejected-v2"})  # prompt comparison
    assert not _is_official({**base, "job": "L9"})
