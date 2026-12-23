"""Real-ship AIS loading, hourly resampling, passages, shortlist and store, on small made-up AIS files."""

from __future__ import annotations

import json
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest

from app.realdata import ais, clause, hourly, shortlist, store, weather

HEADER = (
    "# Timestamp,Type of mobile,MMSI,Latitude,Longitude,Navigational status,ROT,SOG,COG,Heading,IMO,Callsign,"
    "Name,Ship type,Cargo type,Width,Length,Type of position fixing device,Draught,Destination,ETA,"
    "Data source type,A,B,C,D"
)
DAY = date(2030, 1, 1)
CARGO, TANKER, SMALL = 999000001, 999000002, 999000003


def _row(ts: datetime, mmsi: int, lat: str, lon: str, sog: str, **static: str) -> str:
    s = {"imo": "Unknown", "name": "", "type": "Undefined", "length": "", "draught": "", "dest": "TESTPORT", **static}
    return (
        f"{ts:%d/%m/%Y %H:%M:%S},Class A,{mmsi},{lat},{lon},Under way using engine,0,{sog},90.0,90,"
        f"{s['imo']},Unknown,{s['name']},{s['type']},,30,{s['length']},GPS,{s['draught']},{s['dest']},,AIS,,,,"
    )


def _make_day(root: Path) -> None:
    t0 = datetime(2030, 1, 1)
    rows = [HEADER]
    # static messages: no position, identity only
    rows.append(
        _row(t0, CARGO, "", "", "", imo="9999999", name="TEST CARGO", type="Cargo", length="180", draught="10.2")
    )
    rows.append(_row(t0, TANKER, "", "", "", name="TEST TANKER", type="Tanker", length="180"))
    rows.append(_row(t0, SMALL, "", "", "", name="TEST SMALL", type="Cargo", length="80"))
    for i in range(6):
        ts = t0 + timedelta(minutes=10 * i)
        rows.append(_row(ts, CARGO, "55.0", f"{10 + 0.03 * i:.2f}", "12.0"))
        rows.append(_row(ts, TANKER, "56.0", "11.0", "12.0"))
        rows.append(_row(ts, SMALL, "57.0", "11.0", "12.0"))
    rows.append(_row(t0, CARGO, "55.0", "10.00", "12.0"))  # exact duplicate of the first fix
    rows.append(_row(t0 + timedelta(minutes=5), CARGO, "91.0", "181.0", "102.3"))  # "not available" values
    rows.append(_row(t0, CARGO, "", "", "", type="Cargo", length="180", dest='"PORT SAID,EGYPT"'))  # quoted comma
    rows.append(_row(t0, CARGO, "", "", "", type="Cargo", length="180", dest="ODD,PORT"))  # broken: extra column
    p = ais.paths(DAY, root)
    p["zip"].parent.mkdir(parents=True)
    with zipfile.ZipFile(p["zip"], "w") as z:
        z.writestr(p["csv"].name, "\n".join(rows) + "\n")


def test_extract_day_keeps_only_cargo_ships_of_length(tmp_path: Path) -> None:
    _make_day(tmp_path)
    out = ais.extract_day(DAY, tmp_path)
    assert out["ships"] == 1
    assert out["rejected_rows"] == 1  # the broken line is skipped and counted, not fatal
    p = ais.paths(DAY, tmp_path)
    assert not p["zip"].exists() and not p["csv"].exists()  # raw files removed
    con = duckdb.connect()
    static = con.execute(f"SELECT * FROM read_parquet('{p['static'].as_posix()}')").df()
    assert static["mmsi"].tolist() == [CARGO]
    assert static.loc[0, "name"] == "TEST CARGO" and static.loc[0, "length_m"] == 180
    assert "PORT SAID,EGYPT" in list(static.loc[0, "destinations"])
    pos = con.execute(f"SELECT * FROM read_parquet('{p['positions'].as_posix()}')").df()
    assert set(pos["mmsi"]) == {CARGO}
    fixes = pos.dropna(subset=["lat"])
    assert len(fixes) == 6  # duplicate removed, invalid position dropped
    assert fixes["sog"].notna().all()
    assert pos["draught"].dropna().tolist() == [10.2]  # draught-only static row kept


def _track(hours: float, start: datetime, lat: float = 55.0, lon: float = 10.0, sog: float = 12.0) -> pd.DataFrame:
    """Reports every 5 minutes moving east at `sog` knots."""
    n = int(hours * 12)
    ts = [start + timedelta(minutes=5 * i) for i in range(n)]
    deg_per_report = sog / 12 / (60 * np.cos(np.radians(lat)))
    return pd.DataFrame(
        {
            "ts": ts,
            "mmsi": CARGO,
            "lat": lat,
            "lon": lon + deg_per_report * np.arange(n),
            "nav_status": "Under way using engine",
            "sog": sog,
            "cog": 90.0,
            "heading": 90.0,
            "draught": np.nan,
        }
    )


def _voyage() -> pd.DataFrame:
    t0 = datetime(2030, 1, 1)
    a = _track(30, t0)  # 30 h steaming
    stop = _track(4, t0 + timedelta(hours=30), lon=float(a["lon"].iloc[-1]), sog=0.0)  # 4 h stopped (port)
    b = _track(10, t0 + timedelta(hours=34), lon=float(a["lon"].iloc[-1]))  # 10 h steaming
    # 8 h with no reports (out of coverage), then 7 h steaming
    c = _track(7, t0 + timedelta(hours=52), lon=float(b["lon"].iloc[-1]) + 1.5)
    draught = pd.DataFrame({"ts": [t0], "mmsi": [CARGO], "draught": [9.8]})
    return pd.concat([a, stop, b, c, draught], ignore_index=True).sort_values("ts")


def test_hourly_resample_matches_speed_and_marks_gaps() -> None:
    h = hourly.to_hourly(_voyage())
    assert len(h) == 59  # every hour from the first to the last report
    steaming = h[h["state"] == "steaming"]
    assert steaming["track_nm"].iloc[1:5].between(11.5, 12.5).all()  # distance agrees with 12 kn
    assert (h["state"] == "no_data").sum() == 8
    assert (h.loc[h["state"] == "no_data", "complete"] == False).all()  # noqa: E712
    assert h["draught_m"].iloc[-1] == 9.8  # carried forward


def test_passages_split_at_port_stays_and_coverage_gaps() -> None:
    h = hourly.split_passages(hourly.to_hourly(_voyage()))
    ps = hourly.summarise_passages(h)
    assert ps["passage"].tolist() == [1, 2, 3]
    assert ps["steaming_hours"].tolist() == [30, 10, 7]
    assert ps["longest_steaming_run_h"].tolist() == [30, 10, 7]
    assert hourly.longest_run_hours(h) == 30


def test_short_passages_are_dropped() -> None:
    t0 = datetime(2030, 1, 1)
    h = hourly.split_passages(hourly.to_hourly(_track(3, t0)))
    assert h["passage"].isna().all()


def test_isolated_position_spike_is_removed() -> None:
    p = _track(2, datetime(2030, 1, 1))
    p.loc[10, "lat"] = 57.0  # 120 nm off the track for one report
    cleaned = hourly.remove_spikes(p)
    assert len(cleaned) == len(p) - 1
    assert cleaned["lat"].max() == 55.0


def _write_parquet(root: Path, pos: pd.DataFrame, length: float = 180.0) -> None:
    (root / "positions").mkdir(parents=True, exist_ok=True)
    (root / "static").mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.register("pos", pos)
    con.execute(f"COPY pos TO '{(root / 'positions' / '2030-01-01.parquet').as_posix()}' (FORMAT parquet)")
    static = pd.DataFrame(
        {
            "mmsi": [CARGO],
            "day": [pd.Timestamp("2030-01-01")],
            "imo": ["9999999"],
            "name": ["TEST CARGO"],
            "length_m": [length],
            "width_m": [30.0],
            "draught_min_m": [9.8],
            "draught_max_m": [9.8],
        }
    )
    con.register("st", static)
    con.execute(f"COPY st TO '{(root / 'static' / '2030-01-01.parquet').as_posix()}' (FORMAT parquet)")


def test_shortlist_ranks_by_continuous_steaming(tmp_path: Path) -> None:
    _write_parquet(tmp_path, _voyage())
    df = shortlist.screen(tmp_path)
    assert df["mmsi"].tolist() == [CARGO]
    assert df.loc[0, "longest_run_h"] == 30 and df.loc[0, "runs_24h"] == 1


def test_shortlist_skips_ships_outside_the_length_range(tmp_path: Path) -> None:
    _write_parquet(tmp_path, _voyage(), length=90.0)
    assert shortlist.screen(tmp_path).empty


def test_store_uses_codes_and_keeps_identity_local(tmp_path: Path) -> None:
    _write_parquet(tmp_path, _voyage())
    summary = store.build([CARGO], tmp_path)
    assert list(summary) == ["SHIP-A"]
    assert summary["SHIP-A"]["passages"] == 3
    assert json.loads(store.ships_path(tmp_path).read_text()) == {"SHIP-A": CARGO}
    con = duckdb.connect(str(store.db_path(tmp_path)))
    cols = {r[0] for r in con.execute("DESCRIBE ais_hourly").fetchall()}
    assert "ship" in cols and not cols & {"mmsi", "imo", "name"}
    assert con.execute("SELECT count(*) FROM passages").fetchone() == (3,)
    # rebuilding replaces the ship's rows instead of duplicating them
    con.close()
    store.build([CARGO], tmp_path)
    con = duckdb.connect(str(store.db_path(tmp_path)))
    assert con.execute("SELECT count(*) FROM passages").fetchone() == (3,)


@pytest.mark.parametrize(
    ("lat1", "lon1", "lat2", "lon2", "nm"), [(0.0, 0.0, 1.0, 0.0, 60.04), (55.0, 10.0, 55.0, 10.0, 0.0)]
)
def test_haversine(lat1: float, lon1: float, lat2: float, lon2: float, nm: float) -> None:
    got = hourly.haversine_nm(np.array([lat1]), np.array([lon1]), np.array([lat2]), np.array([lon2]))[0]
    assert got == pytest.approx(nm, abs=0.05)


# --- weather (D26) -----------------------------------------------------------------------------------


def _fake_weather(calls: list[str], **over: float) -> weather.Getter:
    """A stand-in for Open-Meteo: 24 hourly values per location, grid point on the requested cell unless
    `grid_offset_deg` moves the wave grid point away (a coastal hour)."""
    v = {"wind": 10.0, "wind_ifs": 10.0, "hs_ewam": 0.8, "hs_mfwam": 0.8, "cur_kmh": 1.852, "cur_dir": 90.0}
    v.update(over)

    def get(url: str, params: dict[str, object]) -> object:
        calls.append(url)
        lats = [float(x) for x in str(params["latitude"]).split(",")]
        lons = [float(x) for x in str(params["longitude"]).split(",")]
        day = str(params["start_date"])
        times = [f"{day}T{h:02d}:00" for h in range(24)]
        marine = "marine" in url
        off = v.get("grid_offset_deg", 0.0) if marine else 0.0
        out = []
        for la, lo in zip(lats, lons, strict=True):
            if url == weather.ARCHIVE_URL:
                hourly_vals = {
                    "wind_speed_10m_era5": [v["wind"]] * 24,
                    "wind_direction_10m_era5": [200] * 24,
                    "wind_speed_10m_ecmwf_ifs": [v["wind_ifs"]] * 24,
                }
            elif params["models"] == "ewam":
                hourly_vals = {"wave_height": [v["hs_ewam"]] * 24}
            else:
                hourly_vals = {
                    "wave_height_meteofrance_wave": [v["hs_mfwam"]] * 24,
                    "ocean_current_velocity_meteofrance_currents": [v["cur_kmh"]] * 24,
                    "ocean_current_direction_meteofrance_currents": [v["cur_dir"]] * 24,
                }
            out.append({"latitude": la + off, "longitude": lo, "hourly": {"time": times, **hourly_vals}})
        return out

    return get


def _no_wait() -> weather._Throttle:
    return weather._Throttle(10**9, sleep=lambda s: None)


def _weather_db(tmp_path: Path, **over: float) -> pd.DataFrame:
    _write_parquet(tmp_path, _voyage())
    store.build([CARGO], tmp_path)
    weather.fetch(["SHIP-A"], tmp_path, get=_fake_weather([], **over), throttle=_no_wait(), progress=lambda m: None)
    weather.build(["SHIP-A"], tmp_path)
    con = duckdb.connect(str(store.db_path(tmp_path)))
    try:
        return con.execute("SELECT * FROM ship_weather WHERE state = 'steaming' ORDER BY hour").df()
    finally:
        con.close()


@pytest.mark.parametrize(
    ("kn", "bf"),
    [(0.4, 0), (0.5, 1), (3.4, 1), (3.5, 2), (10.4, 3), (10.5, 4), (16.4, 4), (16.5, 5), (63.4, 11), (64, 12)],
)
def test_beaufort_uses_whole_knot_ranges(kn: float, bf: int) -> None:
    assert weather.beaufort([kn])[0] == bf


def test_weather_is_cached_and_not_fetched_twice(tmp_path: Path) -> None:
    _write_parquet(tmp_path, _voyage())
    store.build([CARGO], tmp_path)
    calls: list[str] = []
    kw = {"get": _fake_weather(calls), "throttle": _no_wait(), "progress": lambda m: None}
    first = weather.fetch(["SHIP-A"], tmp_path, **kw)  # type: ignore[arg-type]
    assert calls and all(n > 0 for n in first.values())
    n = len(calls)
    second = weather.fetch(["SHIP-A"], tmp_path, **kw)  # type: ignore[arg-type]
    assert len(calls) == n and all(v == 0 for v in second.values())


def test_good_weather_needs_wind_waves_and_open_water(tmp_path: Path) -> None:
    calm = _weather_db(tmp_path / "calm")
    assert len(calm) > 0 and calm["good_weather"].all() and calm["sources_agree"].all()
    assert (calm["bf"] == 3).all()
    windy = _weather_db(tmp_path / "windy", wind=17.0, wind_ifs=17.0)
    assert not windy["good_weather"].any() and (windy["bf"] == 5).all()
    rough = _weather_db(tmp_path / "rough", hs_ewam=1.3, hs_mfwam=1.3)
    assert not rough["good_weather"].any()
    coastal = _weather_db(tmp_path / "coastal", grid_offset_deg=0.2)  # wave grid point ~22 km away
    assert coastal["coastal"].all() and not coastal["good_weather"].any()


def test_missing_wave_value_means_no_sea_data_not_bad_weather(tmp_path: Path) -> None:
    d = _weather_db(tmp_path, hs_ewam=float("nan"))
    assert d["no_sea_data"].all() and not d["coastal"].any() and not d["good_weather"].any()


def test_second_opinion_disagreement_is_flagged(tmp_path: Path) -> None:
    d = _weather_db(tmp_path, hs_mfwam=1.6)
    assert d["good_weather"].all() and not d["sources_agree"].any()


def test_current_along_track_gives_speed_through_water(tmp_path: Path) -> None:
    # ship steams east at 12 kn; a 1 kn current flowing east adds 1 kn to speed over ground
    d = _weather_db(tmp_path)
    mid = d.iloc[2:-2]
    assert mid["cog_deg"].sub(90).abs().max() < 1
    assert mid["current_along_kn"].sub(1.0).abs().max() < 0.02
    assert mid["stw_est_kn"].sub(11.0).abs().max() < 0.05
    head = _weather_db(tmp_path / "head", cur_dir=270.0)  # current against the ship
    assert head.iloc[2:-2]["stw_est_kn"].sub(13.0).abs().max() < 0.05


# --- Clause 29 assessment (D27) ----------------------------------------------------------------------


def _hours(n: int = 60, sog: float = 12.5, **set_rows: dict[int, dict[str, object]]) -> pd.DataFrame:
    """`n` steaming hours of one passage in open water and good weather."""
    t0 = pd.Timestamp("2030-01-01")
    h = pd.DataFrame(
        {
            "ship": "SHIP-A",
            "hour": [t0 + pd.Timedelta(hours=i) for i in range(n)],
            "passage": 1,
            "state": "steaming",
            "lat": 57.0,
            "lon": 7.0,
            "complete": True,
            "no_sea_data": False,
            "coastal": False,
            "wind_ok": True,
            "wave_ok": True,
            "bf": 3.0,
            "bf_ifs": 3.0,
            "hs_ewam_m": 0.8,
            "hs_mfwam_m": 0.8,
            "sog_median_kn": sog,
            "stw_est_kn": sog,
            "current_along_kn": 0.0,
            "sources_agree": True,
        }
    )
    for col, rows in set_rows.items():
        for i, v in rows.items():
            h.loc[i, col] = v
    return h


def _passages(h: pd.DataFrame, nm: float = 600.0) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ship": ["SHIP-A"],
            "passage": [1],
            "start": [h["hour"].min()],
            "end": [h["hour"].max()],
            "track_nm": [nm],
            "sog_median_kn": [float(h["sog_median_kn"].median())],
        }
    )


def test_below_warranty_gives_time_lost() -> None:
    h = _hours()
    pa = clause.assess(h, _passages(h))["passage_assessment"].iloc[0]
    t = clause.terms()
    assert pa["status"] == "below_warranty" and pa["gw_days"] == 2 and pa["robust"]
    assert pa["time_lost_h"] == pytest.approx(600 / 12.5 - 600 / t["threshold_kn"])
    assert pa["claim_if_warranty_above_kn"] == pytest.approx(12.5 + t["tolerance_kn"])


def test_strait_hours_bridge_a_day_but_not_in_strict_reading() -> None:
    gb = {i: 55.5 for i in range(20, 24)}  # four hours in the Great Belt box
    h = _hours(lat=gb, lon={i: 10.9 for i in gb})  # type: ignore[arg-type]
    out = clause.assess(h, _passages(h))
    pa, days = out["passage_assessment"].iloc[0], out["gw_days"]
    assert (out["hour_assessment"]["status"] == "strait").sum() == 4
    assert pa["gw_days"] == 2 and pa["gw_days_strict"] == 1
    assert days["speed_hours"].tolist() == [20, 24]  # strait hours left out of the first day's speed


def test_bad_weather_hour_breaks_the_day() -> None:
    h = _hours(n=48, wind_ok={23: False}, bf={23: 5.0})  # type: ignore[arg-type]
    pa = clause.assess(h, _passages(h))["passage_assessment"].iloc[0]
    assert pa["gw_days"] == 1 and pa["bad_weather_hours"] == 1  # hours 24-47 only


def test_slow_steaming_passage_is_not_assessed() -> None:
    h = _hours(sog=10.0)
    pa = clause.assess(h, _passages(h))["passage_assessment"].iloc[0]
    assert pa["status"] == "not_assessable_slow_steaming" and pd.isna(pa["time_lost_h"])


def test_verdict_that_depends_on_the_weather_source_is_not_robust() -> None:
    h = _hours(hs_mfwam_m={i: 1.5 for i in range(60)})  # type: ignore[arg-type]
    pa = clause.assess(h, _passages(h))["passage_assessment"].iloc[0]
    assert pa["status"] == "below_warranty" and pa["verdict_second_weather"] is None and not pa["robust"]


def test_real_ship_api_explains_when_no_data_is_present(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setattr(ais, "REAL_DIR", tmp_path / "nothing")
    c = TestClient(app)
    body = c.get("/api/real/ships").json()
    assert body["available"] is False and "ais-fetch" in body["how"] and "Open-Meteo" in body["attribution"]
    assert c.get("/api/real/ships/SHIP-A").status_code == 404
