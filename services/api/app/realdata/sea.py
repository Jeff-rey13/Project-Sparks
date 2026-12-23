"""Sea conditions at a place and time, and a check of the weather a noon report gives (D28).

Wind comes from Open-Meteo: the forecast API for today and the last 80 days, the ERA5 archive
before that. Waves come from DWD EWAM in Europe and from Open-Meteo's best global wave model
elsewhere. Currents come from Météo-France SMOC. All of it is model data at the nearest sea grid
point, not an observation at the ship, and none of it is for navigation.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx

from app.realdata import weather

FORECAST = "https://api.open-meteo.com/v1/forecast"
ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
MARINE = "https://marine-api.open-meteo.com/v1/marine"
GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_PAST_DAYS = 80
KMH_TO_KN = 1 / 1.852
NOTE = "Model data at the nearest sea grid point, not an observation at the ship. Not for navigation."
ATTRIBUTION = "Weather data by Open-Meteo.com (CC BY 4.0): ECMWF, DWD, Météo-France, Copernicus."

# A reported value counts as consistent when it lies within the model's range over the report
# period, widened by these margins (D28). They are tool tolerances, not industry rules.
BF_MARGIN = 1
WAVE_MARGIN_M = 0.5

# Named sea areas that the geocoder does not know: a point in open water inside each area.
SEA_AREAS: dict[str, tuple[float, float]] = {
    "kattegat": (56.9, 11.6),
    "skagerrak": (58.0, 9.5),
    "great belt": (55.5, 10.95),
    "storebaelt": (55.5, 10.95),
    "the sound": (55.9, 12.7),
    "oresund": (55.9, 12.7),
    "fehmarn belt": (54.55, 11.2),
    "kiel bay": (54.6, 10.4),
    "arkona basin": (54.9, 13.6),
    "bornholm basin": (55.3, 15.5),
    "baltic proper": (57.0, 19.0),
    "gulf of finland": (59.8, 25.0),
    "gulf of bothnia": (62.0, 19.5),
    "gulf of riga": (57.6, 23.5),
    "german bight": (54.2, 7.5),
    "north sea": (56.0, 3.5),
    "dover strait": (51.0, 1.5),
    "english channel": (50.2, -1.5),
}

Get = Callable[[str, dict[str, Any]], dict[str, Any]]


def _http_get(url: str, params: dict[str, Any]) -> dict[str, Any]:
    r = httpx.get(url, params=params, timeout=30, headers={"User-Agent": "Sparks/1.0"})
    out: dict[str, Any] = r.json()
    if r.status_code != 200:
        out.setdefault("error", True)
    return out


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


def _r(v: float | None, nd: int = 1) -> float | None:
    return None if v is None else round(float(v), nd)


def locate(place: str | None, lat: float | None, lon: float | None, get: Get = _http_get) -> dict[str, Any]:
    """Resolve a sea area, a port or town name, or "lat, lon" text to a point."""
    if lat is not None and lon is not None:
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return {"error": "Latitude must be -90 to 90 and longitude -180 to 180."}
        return {"name": f"{lat:.2f}, {lon:.2f}", "lat": lat, "lon": lon, "kind": "position"}
    if not place or not place.strip():
        return {"error": "Give a place name or a latitude and longitude."}
    text = place.strip()
    m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)\s*", text)
    if m:
        return locate(None, float(m.group(1)), float(m.group(2)), get)
    key = re.sub(r"[^a-z ]", "", text.lower().replace("ø", "o").replace("æ", "ae")).strip()
    key = re.sub(r"^the (?!sound)", "", key)
    if key in SEA_AREAS:
        la, lo = SEA_AREAS[key]
        return {"name": text, "lat": la, "lon": lo, "kind": "sea area"}
    res = get(GEOCODE, {"name": text, "count": 1, "language": "en"}).get("results") or []
    if not res:
        return {"error": f"Could not find '{text}'. Try a port name, a sea area or a latitude and longitude."}
    g = res[0]
    return {
        "name": ", ".join(x for x in (g.get("name"), g.get("country")) if x),
        "lat": g["latitude"],
        "lon": g["longitude"],
        "kind": "port or town (sea conditions are for the nearest sea grid point)",
    }


def _hourly(lat: float, lon: float, start: date, end: date, get: Get) -> dict[str, list[Any]]:
    """Hourly wind (kn), gusts, direction, wave height and current for whole UTC days."""
    today = datetime.now(UTC).date()
    base = {"latitude": lat, "longitude": lon, "timezone": "GMT", "cell_selection": "sea"}
    days = {"start_date": start.isoformat(), "end_date": end.isoformat()}
    recent = (today - start).days <= FORECAST_PAST_DAYS
    wind_vars = "wind_speed_10m,wind_direction_10m" + (",wind_gusts_10m" if recent else "")
    wind = get(
        FORECAST if recent else ARCHIVE,
        {**base, **days, "hourly": wind_vars, "wind_speed_unit": "kn", **({} if recent else {"models": "era5"})},
    )
    if wind.get("error"):
        raise RuntimeError(wind.get("reason") or "wind data unavailable")
    waves = get(MARINE, {**base, **days, "hourly": "wave_height", "models": "ewam"})
    wave_model = "DWD EWAM"
    if waves.get("error") or not any(v is not None for v in waves.get("hourly", {}).get("wave_height", [])):
        waves = get(MARINE, {**base, **days, "hourly": "wave_height"})
        wave_model = "Open-Meteo best wave model"
    cur = get(
        MARINE,
        {**base, **days, "hourly": "ocean_current_velocity,ocean_current_direction", "models": "meteofrance_currents"},
    )
    w, h, c = wind.get("hourly", {}), waves.get("hourly", {}), cur.get("hourly", {})
    n = len(w.get("time", []))

    def col(d: dict[str, list[Any]], k: str) -> list[Any]:
        v = d.get(k) or []
        return list(v) + [None] * (n - len(v))

    return {
        "time": w.get("time", []),
        "wind_kn": col(w, "wind_speed_10m"),
        "gust_kn": col(w, "wind_gusts_10m"),
        "wind_dir": col(w, "wind_direction_10m"),
        "hs_m": col(h, "wave_height"),
        "current_kmh": col(c, "ocean_current_velocity"),
        "current_dir": col(c, "ocean_current_direction"),
        "_grid": [wind.get("latitude"), wind.get("longitude")],
        "_wave_grid": [waves.get("latitude"), waves.get("longitude")],
        "_wave_model": [wave_model],
        "_wind_model": ["ECMWF/DWD forecast models" if recent else "ERA5 reanalysis"],
    }


def _bf(kn: float | None) -> int | None:
    return None if kn is None else int(weather.beaufort([kn])[0])


def _good(bf: int | None, hs: float | None) -> bool | None:
    if bf is None or hs is None:
        return None
    return bf <= weather.GOOD_WEATHER_MAX_BF and hs <= weather.GOOD_WEATHER_MAX_HS_M


def _sources(h: dict[str, list[Any]], lat: float, lon: float) -> dict[str, Any]:
    out: dict[str, Any] = {"wind_model": h["_wind_model"][0], "wave_model": h["_wave_model"][0]}
    for key, (gl, gn) in (("wind_grid_km", h["_grid"]), ("wave_grid_km", h["_wave_grid"])):
        out[key] = _r(_km(lat, lon, gl, gn), 0) if gl is not None and gn is not None else None
    return out


def sea_conditions(
    place: str | None = None,
    lat: float | None = None,
    lon: float | None = None,
    day: str | None = None,
    *,
    get: Get = _http_get,
) -> dict[str, Any]:
    """Wind, Beaufort, waves and current at a place: now and the next 24 h, or every 3 h on a past day."""
    loc = locate(place, lat, lon, get)
    if "error" in loc:
        return loc
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0, tzinfo=None)
    if day:
        try:
            d = date.fromisoformat(day)
        except ValueError:
            return {"error": "Give the date as YYYY-MM-DD."}
        if d > now.date():
            return {"error": "That date is in the future. Ask without a date for now and the next 24 hours."}
        h = _hourly(loc["lat"], loc["lon"], d, d, get)
        pick = list(range(0, len(h["time"]), 3))
    else:
        h = _hourly(loc["lat"], loc["lon"], now.date(), now.date() + timedelta(days=1), get)
        stamps = [datetime.fromisoformat(t) for t in h["time"]]
        first = next((i for i, t in enumerate(stamps) if t >= now), 0)
        pick = [i for i in range(first, min(first + 25, len(stamps)), 6)]
    rows = []
    for i in pick:
        bf, hs = _bf(h["wind_kn"][i]), h["hs_m"][i]
        rows.append(
            {
                "time_utc": h["time"][i].replace("T", " "),
                "wind_kn": _r(h["wind_kn"][i]),
                "gust_kn": _r(h["gust_kn"][i]),
                "wind_from_deg": h["wind_dir"][i],
                "beaufort": bf,
                "wave_height_m": _r(hs, 2),
                "current_kn": _r(h["current_kmh"][i] * KMH_TO_KN) if h["current_kmh"][i] is not None else None,
                "current_toward_deg": h["current_dir"][i],
                "good_weather_under_clause_29": _good(bf, hs),
            }
        )
    if not rows:
        return {"error": "No weather data for that place and time."}
    return {
        "place": loc["name"],
        "place_kind": loc["kind"],
        "lat": _r(loc["lat"], 2),
        "lon": _r(loc["lon"], 2),
        "date": day or "now and the next 24 hours",
        "conditions": rows,
        "good_weather_rule": (
            f"Clause 29 good weather: Beaufort {weather.GOOD_WEATHER_MAX_BF} or less and waves "
            f"{weather.GOOD_WEATHER_MAX_HS_M} m or less."
        ),
        "sources": _sources(h, loc["lat"], loc["lon"]),
        "note": NOTE,
        "attribution": ATTRIBUTION,
    }


def check_reported_weather(
    lat: float,
    lon: float,
    report_date: str,
    reported_beaufort: int | None = None,
    reported_wave_m: float | None = None,
    *,
    get: Get = _http_get,
) -> dict[str, Any]:
    """Compare a noon report's weather with the model over the 24 hours before local noon."""
    if reported_beaufort is None and reported_wave_m is None:
        return {"error": "Give the reported Beaufort force or wave height to check."}
    loc = locate(None, lat, lon, get)
    if "error" in loc:
        return loc
    try:
        d = date.fromisoformat(str(report_date)[:10])
    except ValueError:
        return {"error": "Give the report date as YYYY-MM-DD."}
    # local noon from longitude (15 degrees per hour), as ships keep zone time close to it
    noon = datetime(d.year, d.month, d.day, 12) - timedelta(hours=round(lon / 15))
    start = noon - timedelta(hours=24)
    if noon > datetime.now(UTC).replace(tzinfo=None):
        return {"error": "That report's noon has not happened yet."}
    h = _hourly(lat, lon, start.date(), noon.date(), get)
    idx = [i for i, t in enumerate(h["time"]) if start < datetime.fromisoformat(t) <= noon]
    bfs = [b for b in (_bf(h["wind_kn"][i]) for i in idx) if b is not None]
    hss = [x for x in (h["hs_m"][i] for i in idx) if x is not None]
    if not bfs:
        return {"error": "No model wind for that position and date."}
    at_noon = idx[-1] if idx else None

    def verdict(reported: float, lo: float, hi: float, margin: float) -> str:
        if reported > hi + margin:
            return "reported worse than the model"
        if reported < lo - margin:
            return "reported better than the model"
        return "consistent with the model"

    out: dict[str, Any] = {
        "position": loc["name"],
        "report_date": d.isoformat(),
        "period_utc": f"{start:%Y-%m-%d %H:%M} to {noon:%Y-%m-%d %H:%M}",
        "model_beaufort_range": [min(bfs), max(bfs)],
        "model_beaufort_at_noon": _bf(h["wind_kn"][at_noon]) if at_noon is not None else None,
        "model_wave_range_m": [_r(min(hss), 2), _r(max(hss), 2)] if hss else None,
        "model_wave_at_noon_m": _r(h["hs_m"][at_noon], 2) if at_noon is not None else None,
        "model_good_weather_hours": sum(1 for i in idx if _good(_bf(h["wind_kn"][i]), h["hs_m"][i]) is True),
        "hours_checked": len(idx),
    }
    if reported_beaufort is not None:
        out["reported_beaufort"] = reported_beaufort
        out["beaufort_check"] = verdict(reported_beaufort, min(bfs), max(bfs), BF_MARGIN)
    if reported_wave_m is not None and hss:
        out["reported_wave_m"] = reported_wave_m
        out["wave_check"] = verdict(reported_wave_m, min(hss), max(hss), WAVE_MARGIN_M)
    rep_good = _good(
        reported_beaufort if reported_beaufort is not None else min(bfs),
        reported_wave_m if reported_wave_m is not None else (min(hss) if hss else None),
    )
    model_good = out["model_good_weather_hours"] == len(idx) and len(idx) > 0
    out["good_weather_day_as_reported"] = rep_good
    out["good_weather_day_in_model"] = model_good
    if rep_good is not None and rep_good != model_good:
        out["claim_impact"] = (
            "The report keeps this day out of the good-weather count, but the model would count it."
            if model_good
            else "The report counts this as a good-weather day, but the model does not."
        )
    out["tolerance"] = f"Consistent means within the model range ±{BF_MARGIN} Beaufort or ±{WAVE_MARGIN_M} m."
    out["sources"] = _sources(h, lat, lon)
    out["note"] = NOTE
    out["attribution"] = ATTRIBUTION
    return out
