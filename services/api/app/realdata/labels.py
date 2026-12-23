"""Phase 5: label a sample of real-ship hours from independent evidence and score the classifier (D29).

The labels must not reuse the classifier's inputs, or the score only measures the code against itself.
Each label therefore comes from evidence the classifier never reads:

- under way: the navigational status the ship broadcast, and the speed implied by its raw positions
  (the classifier uses the reported speed over ground);
- narrow water: land within reach on both sides of the track, measured on the Natural Earth coastline
  (the classifier uses hand-drawn strait boxes);
- wind: observations at the nearest DMI weather station (the classifier uses ERA5 model wind).

Wave height has no independent source here, so it is not labelled. Labels and evidence are written to
data/real/labels.csv, which stays local like the rest of the real data.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import duckdb
import httpx
import numpy as np
import pandas as pd

from app.realdata import ais, store, weather

DMI = "https://opendataapi.dmi.dk/v2/metObs/collections"
LAND = Path(__file__).resolve().parents[4] / "apps" / "web" / "public" / "north-sea-baltic-land.json"
SEED = 29
PER_STATUS = 30
MIN_PINGS = 6  # fewer raw reports in the hour and the under-way label is "insufficient"
UNDER_WAY_KN = 5.0  # position-derived speed at or above this counts as making way (same cut as the hour states)
UNDER_WAY_STATUS = {"Under way using engine", "Constrained by her draught", "Restricted maneuverability"}
NARROW_KM = 10.0  # land within this distance on both sides of the track means narrow water
WIDTH_SEARCH_KM = 40.0  # channel width is measured out to this distance on each side
STATION_KM = 25.0  # nearest wind station must be this close
MS_TO_KN = 3600 / 1852
Log = Callable[[str], None]


def _km(lat1: Any, lon1: Any, lat2: Any, lon2: Any) -> Any:
    p1, p2 = np.radians(lat1), np.radians(lat2)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(np.radians(lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * np.arcsin(np.sqrt(a))


# ---------------------------------------------------------------- sample


def sample(con: duckdb.DuckDBPyConnection, per_status: int = PER_STATUS) -> pd.DataFrame:
    """A fixed stratified sample: up to `per_status` hours of each status, the same on every run."""
    h = con.execute(
        "SELECT a.ship, a.hour, a.passage, a.status, a.lat, a.lon, a.sog_median_kn, a.bf, w.cog_deg, w.wind_kn "
        "FROM hour_assessment a JOIN ship_weather w USING (ship, hour)"
    ).df()
    parts = [g.sample(min(per_status, len(g)), random_state=SEED) for _, g in h.groupby("status")]
    return pd.concat(parts).sort_values(["ship", "hour"]).reset_index(drop=True)


# ---------------------------------------------------------------- evidence: raw AIS


def ais_evidence(s: pd.DataFrame, root: Path | None = None) -> pd.DataFrame:
    root = root or ais.REAL_DIR
    mmsi = json.loads(store.ships_path(root).read_text(encoding="utf-8"))
    keys = s[["ship", "hour"]].assign(mmsi=s["ship"].map(mmsi))
    con = duckdb.connect()
    con.register("k", keys)
    pings = con.execute(
        f"""
        SELECT k.ship, k.hour, p.ts, p.lat, p.lon, p.nav_status
        FROM read_parquet('{(root / "positions").as_posix()}/*.parquet') p
        JOIN k ON p.mmsi = k.mmsi AND p.ts >= k.hour AND p.ts < k.hour + INTERVAL 1 HOUR
        ORDER BY k.ship, k.hour, p.ts
        """
    ).df()
    rows = []
    for (ship, hour), g in pings.groupby(["ship", "hour"]):
        fixes = g.dropna(subset=["lat", "lon"])
        speed = None
        if len(fixes) >= MIN_PINGS:
            # median of the first and of the last three fixes, so one bad position cannot set the speed
            a, b = fixes.head(3), fixes.tail(3)
            hrs = (b["ts"].median() - a["ts"].median()).total_seconds() / 3600
            dist_nm = float(_km(a["lat"].median(), a["lon"].median(), b["lat"].median(), b["lon"].median())) / 1.852
            speed = round(dist_nm / hrs, 2) if hrs > 0.25 else None
        status = g["nav_status"].dropna()
        rows.append(
            {
                "ship": ship,
                "hour": hour,
                "pings": len(fixes),
                "nav_status": status.mode().iat[0] if len(status) else None,
                "position_speed_kn": speed,
            }
        )
    return pd.DataFrame(rows, columns=["ship", "hour", "pings", "nav_status", "position_speed_kn"])


# ---------------------------------------------------------------- evidence: coastline


class Land:
    def __init__(self, path: Path = LAND) -> None:
        rings = json.loads(path.read_text(encoding="utf-8"))["rings"]
        self.rings = [np.asarray(r, dtype=float) for r in rings]
        self.boxes = np.array([[r[:, 0].min(), r[:, 0].max(), r[:, 1].min(), r[:, 1].max()] for r in self.rings])

    def contains(self, lon: float, lat: float) -> bool:
        """Even-odd ray casting over every ring whose box holds the point."""
        inside = False
        b = self.boxes
        for i in np.nonzero((b[:, 0] <= lon) & (lon <= b[:, 1]) & (b[:, 2] <= lat) & (lat <= b[:, 3]))[0]:
            x, y = self.rings[i][:, 0], self.rings[i][:, 1]
            x2, y2 = np.roll(x, -1), np.roll(y, -1)
            cross = (y > lat) != (y2 > lat)
            with np.errstate(divide="ignore", invalid="ignore"):
                xi = x + (lat - y) * (x2 - x) / (y2 - y)
            inside ^= bool(np.count_nonzero(cross & (lon < xi)) % 2)
        return inside

    def land_within(self, lat: float, lon: float, bearing_deg: float, km: float, step_km: float = 1.0) -> bool:
        """Is there land along a line from the point, in the given direction, within `km`?"""
        b = math.radians(bearing_deg)
        for d in np.arange(step_km, km + 1e-9, step_km):
            la = lat + (d / 111.32) * math.cos(b)
            lo = lon + (d / (111.32 * math.cos(math.radians(lat)))) * math.sin(b)
            if self.contains(lo, la):
                return True
        return False

    def distance_to_land(
        self, lat: float, lon: float, bearing_deg: float, km: float, step_km: float = 0.5
    ) -> float | None:
        """Distance to the first land along a line, or None if there is none within `km`."""
        b = math.radians(bearing_deg)
        for d in np.arange(step_km, km + 1e-9, step_km):
            la = lat + (d / 111.32) * math.cos(b)
            lo = lon + (d / (111.32 * math.cos(math.radians(lat)))) * math.sin(b)
            if self.contains(lo, la):
                return float(d)
        return None


def coast_evidence(s: pd.DataFrame, land: Land | None = None) -> pd.DataFrame:
    land = land or Land()
    out = []
    for r in s.itertuples():
        cog = r.cog_deg if pd.notna(r.cog_deg) else None
        if cog is None:
            out.append({"ship": r.ship, "hour": r.hour, "land_port": None, "land_starboard": None, "width_km": None})
            continue
        port = land.distance_to_land(r.lat, r.lon, (cog - 90) % 360, WIDTH_SEARCH_KM)
        stbd = land.distance_to_land(r.lat, r.lon, (cog + 90) % 360, WIDTH_SEARCH_KM)
        out.append(
            {
                "ship": r.ship,
                "hour": r.hour,
                "land_port": port is not None and port <= NARROW_KM,
                "land_starboard": stbd is not None and stbd <= NARROW_KM,
                # channel width across the track; open water on either side means wider than the search
                "width_km": port + stbd if port is not None and stbd is not None else None,
            }
        )
    return pd.DataFrame(out)


# ---------------------------------------------------------------- evidence: DMI wind observations


def _get(url: str, params: dict[str, Any]) -> dict[str, Any]:
    r = httpx.get(url, params=params, timeout=120, headers={"User-Agent": "Sparks/1.0"})
    r.raise_for_status()
    out: dict[str, Any] = r.json()
    return out


def wind_stations(start: pd.Timestamp, end: pd.Timestamp, get: Callable[..., dict[str, Any]] = _get) -> pd.DataFrame:
    feats = get(f"{DMI}/station/items", {"limit": 10000, "bbox": "2,53.5,16,58.5"})["features"]
    rows = []
    for f in feats:
        p = f["properties"]
        if "wind_speed" not in (p.get("parameterId") or []):
            continue
        valid_from = pd.Timestamp(p["validFrom"]).tz_localize(None) if p.get("validFrom") else pd.Timestamp.min
        valid_to = pd.Timestamp(p["validTo"]).tz_localize(None) if p.get("validTo") else pd.Timestamp.max
        if valid_from > end or valid_to < start:
            continue
        lon, lat = f["geometry"]["coordinates"][:2]
        rows.append({"station": p["stationId"], "name": p["name"], "lat": lat, "lon": lon, "type": p.get("type")})
    return pd.DataFrame(rows).drop_duplicates("station")


def station_wind(
    station: str, start: pd.Timestamp, end: pd.Timestamp, cache: Path, get: Callable[..., dict[str, Any]] = _get
) -> pd.Series:
    """Hourly mean observed wind (kn) for one station, cached on disk."""
    f = cache / f"dmi_wind_{station}_{start:%Y%m%d}_{end:%Y%m%d}.json"
    if f.exists():
        obs = json.loads(f.read_text(encoding="utf-8"))
    else:
        js = get(
            f"{DMI}/observation/items",
            {
                "stationId": station,
                "parameterId": "wind_speed",
                "datetime": f"{start:%Y-%m-%dT%H:%M:%SZ}/{end:%Y-%m-%dT%H:%M:%SZ}",
                "limit": 300000,
            },
        )
        obs = [[x["properties"]["observed"], x["properties"]["value"]] for x in js["features"]]
        cache.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(obs), encoding="utf-8")
    if not obs:
        return pd.Series(dtype=float)
    df = pd.DataFrame(obs, columns=["t", "ms"])
    df["t"] = pd.to_datetime(df["t"]).dt.tz_localize(None)
    # a 10-minute value stamped 10:10 describes 10:00-10:10, so it belongs to the hour starting 10:00
    df["hour"] = (df["t"] - pd.Timedelta(minutes=1)).dt.floor("h")
    return df.groupby("hour")["ms"].mean() * MS_TO_KN


def wind_evidence(
    s: pd.DataFrame, cache: Path, get: Callable[..., dict[str, Any]] = _get, log: Log = print
) -> pd.DataFrame:
    start, end = s["hour"].min().floor("D"), s["hour"].max().ceil("D") + pd.Timedelta(hours=1)
    st = wind_stations(start, end, get)
    log(f"{len(st)} DMI stations measure wind")
    d = _km(
        s["lat"].to_numpy()[:, None],
        s["lon"].to_numpy()[:, None],
        st["lat"].to_numpy()[None, :],
        st["lon"].to_numpy()[None, :],
    )
    nearest = d.argmin(axis=1)
    out = s[["ship", "hour"]].copy()
    out["station"] = st["station"].to_numpy()[nearest]
    out["station_name"] = st["name"].to_numpy()[nearest]
    out["station_km"] = np.round(d[np.arange(len(s)), nearest], 1)
    out.loc[out["station_km"] > STATION_KM, ["station", "station_name"]] = None
    series: dict[str, pd.Series] = {}
    for sid in sorted(out["station"].dropna().unique()):
        series[sid] = station_wind(sid, start, end, cache, get)
    log(f"wind observations from {len(series)} stations within {STATION_KM:.0f} km")
    out["obs_wind_kn"] = [
        round(float(series[sid].get(h, np.nan)), 1) if isinstance(sid, str) else np.nan
        for sid, h in zip(out["station"], out["hour"], strict=True)
    ]
    return out


# ---------------------------------------------------------------- labels and score


def label(s: pd.DataFrame, ev_ais: pd.DataFrame, ev_coast: pd.DataFrame, ev_wind: pd.DataFrame) -> pd.DataFrame:
    df = s.merge(ev_ais, on=["ship", "hour"], how="left").merge(ev_coast, on=["ship", "hour"], how="left")
    df = df.merge(ev_wind, on=["ship", "hour"], how="left")
    enough = (df["pings"].fillna(0) >= MIN_PINGS) & df["position_speed_kn"].notna()
    moving = df["nav_status"].isin(UNDER_WAY_STATUS) & (df["position_speed_kn"].fillna(0) >= UNDER_WAY_KN)
    df["label_under_way"] = np.where(~enough, "insufficient", np.where(moving, "yes", "no"))
    known = df["land_port"].notna() & df["land_starboard"].notna()
    narrow = df["land_port"].astype("boolean").fillna(False) & df["land_starboard"].astype("boolean").fillna(False)
    df["label_narrow_water"] = np.where(~known, "unknown", np.where(narrow, "yes", "no"))
    df["obs_bf"] = [int(weather.beaufort([v])[0]) if pd.notna(v) else None for v in df["obs_wind_kn"]]
    df["label_wind_ok"] = np.where(
        df["obs_bf"].isna(), "unknown", np.where(df["obs_bf"].fillna(99) <= weather.GOOD_WEATHER_MAX_BF, "yes", "no")
    )
    return df


def _pr(y_true: pd.Series, y_pred: pd.Series) -> dict[str, Any]:
    tp = int((y_true & y_pred).sum())
    fp = int((~y_true & y_pred).sum())
    fn = int((y_true & ~y_pred).sum())
    tn = int((~y_true & ~y_pred).sum())
    n = tp + fp + fn + tn
    return {
        "hours": n,
        "agreement": round((tp + tn) / n, 3) if n else None,
        "precision": round(tp / (tp + fp), 3) if tp + fp else None,
        "recall": round(tp / (tp + fn), 3) if tp + fn else None,
        "confusion": {"both_yes": tp, "classifier_only": fp, "label_only": fn, "both_no": tn},
    }


def score(df: pd.DataFrame) -> dict[str, Any]:
    out: dict[str, Any] = {"hours_labelled": len(df)}
    u = df[df["label_under_way"] != "insufficient"]
    out["under_way"] = _pr(u["label_under_way"] == "yes", u["status"] != "not_steaming")
    w = df[(df["label_under_way"] == "yes") & (df["label_narrow_water"] != "unknown")]
    out["strait_vs_narrow_water"] = _pr(w["label_narrow_water"] == "yes", w["status"] == "strait")
    # descriptive: how wide is the water where the classifier says strait, against other steaming hours
    for name, part in (("strait_hours", w[w["status"] == "strait"]), ("other_hours", w[w["status"] != "strait"])):
        widths = part["width_km"]
        out["strait_vs_narrow_water"][f"{name}_width"] = {
            "hours": len(part),
            "enclosed_within_40_km_each_side": int(widths.notna().sum()),
            "median_width_km": float(widths.median()) if widths.notna().any() else None,
        }
    v = df[(df["label_wind_ok"] != "unknown") & df["bf"].notna()]
    diff = v["bf"].astype(int) - v["obs_bf"].astype(int)
    out["wind"] = {
        **_pr(v["label_wind_ok"] == "yes", v["bf"] <= weather.GOOD_WEATHER_MAX_BF),
        "beaufort_exact": round(float((diff == 0).mean()), 3) if len(v) else None,
        "beaufort_within_1": round(float((diff.abs() <= 1).mean()), 3) if len(v) else None,
        "model_minus_observed_median_bf": float(diff.median()) if len(v) else None,
        "median_station_km": float(v["station_km"].median()) if len(v) else None,
    }
    return out


def run(root: Path | None = None, log: Log = print) -> dict[str, Any]:
    root = root or ais.REAL_DIR
    con = duckdb.connect(str(store.db_path(root)), read_only=True)
    try:
        s = sample(con)
    finally:
        con.close()
    log(f"sample: {len(s)} hours, {s['status'].value_counts().to_dict()}")
    ev_ais = ais_evidence(s, root)
    log(f"raw AIS: {len(ev_ais)} hours with reports")
    ev_coast = coast_evidence(s)
    log("coastline checked")
    ev_wind = wind_evidence(s, root / "dmi", log=log)
    df = label(s, ev_ais, ev_coast, ev_wind)
    df.to_csv(root / "labels.csv", index=False)
    res = score(df)
    (root / "labels_score.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    return res
