"""L1: noon-report email -> structured report.

The model copies values as written (structured output, temperature 0, thinking
off). Code then normalises dates and positions, validates with Pydantic, and runs
the source-span check: every extracted number must be found in the email, or the
field is marked uncertain.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from app.llm import cache, prompts
from app.llm.grounding import find_span
from app.llm.providers import ollama

JOB = "parser"
NUMERIC = [
    "distance_nm",
    "steaming_hours",
    "speed_kn",
    "me_fuel_t",
    "ae_fuel_t",
    "rob_t",
    "bunkers_received_t",
    "beaufort",
    "wave_height_m",
    "draft_mean_m",
    "me_load_pct",
    "rpm",
]
FIELDS = ["report_date", "voyage_id", "lat", "lon", *NUMERIC, "fuel_type", "remarks"]


def schema() -> dict[str, Any]:
    num = {"type": ["number", "null"]}
    s = {"type": ["string", "null"]}
    props: dict[str, Any] = {"date_text": s, "voyage_id": s, "position_text": s, "fuel_type": s, "remarks": s}
    props.update({k: num for k in NUMERIC})
    return {"type": "object", "properties": props, "required": list(props)}


def build_messages(email: str, version: str | None = None) -> list[dict[str, str]]:
    p = prompts.load(JOB, version)
    msgs = [{"role": "system", "content": p["system"]}]
    for ex in p.get("examples", []):
        msgs.append({"role": "user", "content": ex["email"]})
        msgs.append({"role": "assistant", "content": json.dumps(ex["output"])})
    msgs.append({"role": "user", "content": email})
    return msgs


MONTHS = {
    m: i
    for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)
}


def parse_date(text: str | None, year: int) -> date | None:
    if not text:
        return None
    t = text.strip()
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", t)
    if m:
        return date(int(m[1]), int(m[2]), int(m[3]))
    m = re.search(r"(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2,4}))?", t)
    if m:
        y = int(m[3]) if m[3] else year
        y = y + 2000 if y < 100 else y
        try:
            return date(y, int(m[2]), int(m[1]))
        except ValueError:
            return None
    m = re.search(r"(\d{1,2})[\s-]+([A-Za-z]{3})[a-z]*[\s-]*(\d{4})?", t)
    if m and m[2].lower() in MONTHS:
        return date(int(m[3]) if m[3] else year, MONTHS[m[2].lower()], int(m[1]))
    m = re.search(r"([A-Za-z]{3})[a-z]*\s+(\d{1,2})", t)
    if m and m[1].lower() in MONTHS:
        return date(year, MONTHS[m[1].lower()], int(m[2]))
    return None


def parse_position(text: str | None) -> tuple[float | None, float | None]:
    if not text:
        return None, None
    t = text.upper().replace("°", "-").replace("'", "")
    dm = re.findall(r"(\d{1,3})[-\s](\d{1,2}(?:\.\d+)?)\s*([NSEW])", t)
    if len(dm) >= 2:
        vals = {}
        for d, mnt, h in dm[:2]:
            v = int(d) + float(mnt) / 60
            vals["lat" if h in "NS" else "lon"] = -v if h in "SW" else v
        return _r(vals.get("lat")), _r(vals.get("lon"))
    dec = re.findall(r"(-?\d{1,3}\.\d+)\s*([NSEW])?", t)
    if len(dec) >= 2:
        (a, ha), (b, hb) = dec[:2]
        lat = float(a) * (-1 if ha == "S" else 1)
        lon = float(b) * (-1 if hb == "W" else 1)
        return _r(lat), _r(lon)
    return None, None


def _r(v: float | None) -> float | None:
    return None if v is None else round(v, 2)


def normalise(raw: dict[str, Any], email: str, year: int) -> dict[str, Any]:
    """Raw model output -> report fields + per-field source spans and uncertainty."""
    out: dict[str, Any] = {}
    fields: dict[str, dict[str, Any]] = {}

    d = parse_date(raw.get("date_text"), year)
    out["report_date"] = d.isoformat() if d else None
    span = find_span(email, raw.get("date_text"), "text") if raw.get("date_text") else None
    fields["report_date"] = {"value": out["report_date"], "span": span, "uncertain": d is None or span is None}

    vid = raw.get("voyage_id")
    vid = vid.strip().upper() if isinstance(vid, str) and re.fullmatch(r"\s*V\d{2}\s*", vid, re.I) else None
    out["voyage_id"] = vid
    fields["voyage_id"] = {
        "value": vid,
        "span": find_span(email, vid, "text") if vid else None,
        "uncertain": vid is None,
    }

    lat, lon = parse_position(raw.get("position_text"))
    pos_span = find_span(email, raw.get("position_text"), "text") if raw.get("position_text") else None
    for k, v in (("lat", lat), ("lon", lon)):
        out[k] = v
        sp = pos_span or (find_span(email, v, k) if v is not None else None)
        fields[k] = {
            "value": v,
            "span": sp,
            "uncertain": v is None or sp is None,
            "span_failure": v is not None and sp is None,
        }

    for k in NUMERIC:
        v = raw.get(k)
        try:
            v = None if v is None else float(v)
        except (TypeError, ValueError):
            v = None
        if k == "beaufort" and v is not None:
            v = int(v)
        out[k] = v
        sp = find_span(email, v, "number") if v is not None else None
        missing_ok = k == "bunkers_received_t"
        fields[k] = {
            "value": v,
            "span": sp,
            "uncertain": (v is None and not missing_ok) or (v is not None and sp is None),
            "span_failure": v is not None and sp is None,
        }

    ft = (raw.get("fuel_type") or "").upper()
    ft_span = find_span(email, ft, "text") if ft else None
    # not stated in the email -> take it from the ship particulars (VLSFO), not a guess
    out["fuel_type"] = ft if ft in ("VLSFO", "MGO", "HFO") and ft_span else "VLSFO"
    fields["fuel_type"] = {
        "value": out["fuel_type"],
        "span": ft_span,
        "uncertain": False,
        "note": None if ft_span else "From ship particulars",
    }
    rm = raw.get("remarks")
    out["remarks"] = rm.strip() if isinstance(rm, str) else ""
    fields["remarks"] = {"value": out["remarks"], "span": find_span(email, out["remarks"], "text"), "uncertain": False}
    if out["bunkers_received_t"] is None:
        out["bunkers_received_t"] = 0.0
    return {
        "report": out,
        "fields": fields,
        "span_failures": [k for k, f in fields.items() if f.get("span_failure")],
        "uncertain": [k for k, f in fields.items() if f["uncertain"]],
    }


def parse_email(
    email: str, year: int, *, model: str | None = None, version: str | None = None, use_cache: bool = True
) -> dict[str, Any]:
    p = prompts.load(JOB, version)
    model = model or ollama.LLM_MODEL
    k = cache.key(JOB, p["version"], model, email)
    raw = cache.get(k) if use_cache else None
    stats: dict[str, Any] = {"cached": raw is not None}
    if raw is None:
        raw, s = ollama.chat_json(build_messages(email, p["version"]), schema(), model=model, temperature=0.0)
        stats.update(s)
        cache.put(k, JOB, p["version"], model, raw)
    res = normalise(raw, email, year)
    res.update({"raw": raw, "stats": stats, "prompt_version": p["version"], "model": model})
    return res
