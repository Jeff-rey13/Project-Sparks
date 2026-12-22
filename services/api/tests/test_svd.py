"""SVD V2 mapping, formats, export and SVD-style upload."""

from xml.etree import ElementTree as ET

from app.pipeline.ingest import parse_csv
from app.standards import svd


def test_position_format_round_trips():
    assert svd.position(44.0690060, "001043.00", True) == "001043.00,4404.14036,N"
    assert svd.position(-121.3143268, "001043.00", False) == "001043.00,12118.85961,W"
    for v, lat in [(-15.37, True), (117.34, False), (0.5, True)]:
        assert abs(svd.parse_position(svd.position(v, "120000.00", lat)) - v) < 1e-6


def test_mapping_uses_svd_elements():
    assert svd.FIELDS["speed_kn"].imo == "IMO0333"
    assert svd.FIELDS["me_fuel_t"].iso == "jsmea_voy/Consumption/MainEngine"
    assert svd.FUEL_CODES["VLSFO"] == 23 and svd.FUEL_CODES["MGO"] == 17
    imos = [f.imo for f in svd.FIELDS.values()]
    assert len(imos) == len(set(imos))


def test_export_endpoint_xml(client):
    r = client.get("/api/export/svd.xml?voyage=V01")
    assert r.status_code == 200
    root = ET.fromstring(r.content)
    reps = root.findall("NoonReport")
    assert reps and root.get("standard") == svd.SVD_VERSION
    first = {e.get("imo"): e.text for e in reps[0].findall("DataElement")}
    assert first["IMO0597"] == "EV16" and first["IMO0879"] == "1"
    assert first["IMO0603"].endswith("T12:00:00Z") and first["IMO0191"] == "V01"
    assert first["IMO0601"].startswith("120000.00,")


def test_upload_accepts_svd_headers_and_formats():
    csv = (
        b"IMO0603 Ship reporting date time,IMO0191,leg_status,IMO0601,IMO0602,IMO0613,IMO0600,IMO0333,"
        b"IMO0670,IMO0907,IMO0674,IMO0625\n"
        b'2026-06-01T12:00:00Z,V01,laden,"120000.00,1522.20000,S","120000.00,11720.40000,E",'
        b"300,24,12.5,28.1,23,1200,3\n"
    )
    df, errors = parse_csv(csv)
    assert not errors, errors
    r = df.iloc[0]
    assert str(r["report_date"])[:10] == "2026-06-01"
    assert abs(r["lat"] + 15.37) < 1e-4 and abs(r["lon"] - 117.34) < 1e-4
    assert r["fuel_type"] == "VLSFO" and r["speed_kn"] == 12.5


def test_svd_mapping_endpoint(client):
    j = client.get("/api/standards/svd").json()
    assert any(f["imo"] == "IMO0674" and f["field"] == "rob_t" for f in j["fields"])
