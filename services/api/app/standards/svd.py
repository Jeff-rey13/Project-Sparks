"""Smart Maritime Council Standardised Vessel Dataset (SVD) for Noon Reports and
Emissions Reporting, Version 2 (May 2025): field mapping, value formatting and export.

Every IMO data number, element name, unit and ISO 19848 path below is copied from the
SVD V2 spreadsheet and the SVD XML Data Collection Template V2. Sparks covers a subset
of the 209 SVD elements; fields with no SVD element are listed in EXTENSIONS.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any
from xml.etree import ElementTree as ET

SVD_VERSION = "SVD V2 (May 2025)"


@dataclass(frozen=True)
class Element:
    imo: str
    name: str
    unit: str
    iso: str


# Sparks column -> SVD element
FIELDS: dict[str, Element] = {
    "report_date": Element("IMO0603", "Ship reporting date time", "yyyy-mm-ddThh:mm:ssZ", "jsmea_voy/DateAndTime"),
    "voyage_id": Element("IMO0191", "Voyage number", "Text", "jsmea_voy/VoyageInformation/VoyageNumber"),
    "lat": Element(
        "IMO0601", "Ship position when reporting, latitude", "HHMMSS.SS,xxxx.xx,a", "jsmea_voy/ShipPosition/LAT"
    ),
    "lon": Element(
        "IMO0602", "Ship position when reporting, longitude", "HHMMSS.SS,yyyyy.yy,a", "jsmea_voy/ShipPosition/LON"
    ),
    "steaming_hours": Element("IMO0600", "Elapsed time", "HRS", "jsmea_voy/DateAndTime/ElapsedTime"),
    "distance_nm": Element("IMO0613", "Distance over ground", "NM", "jsmea_voy/DistanceAndTime/OverGround/Distance"),
    "speed_kn": Element("IMO0333", "Speed over ground", "KN", "jsmea_voy/ShipSpeed/SOG"),
    "me_fuel_t": Element("IMO0670", "Fuel consumed, by Main Engine", "TNE", "jsmea_voy/Consumption/MainEngine"),
    "ae_fuel_t": Element("IMO0893", "Fuel consumed, by Auxiliary Engine", "TNE", "jsmea_voy/Consumption/AuxEngine"),
    "fuel_type": Element(
        "IMO0907", "Fuel used by Main Engine, coded", "IMO0654 code", "jsmea_voy/Consumption/MainEngine/FuelCode"
    ),
    "rob_t": Element(
        "IMO0674", "Fuel quantity remaining onboard", "TNE", "jsmea_voy/RetentionOfOilOnBoard/FuelType/Mass"
    ),
    "bunkers_received_t": Element("IMO0657", "Fuel bunker received", "TNE", "jsmea_voy/Bunkered/BDN/TotalReceived"),
    "beaufort": Element("IMO0625", "Wind force", "0-12", "jsmea_wea/WeatherCondition/Wind/BeaufortScale"),
    "draft_mean_m": Element("IMO0357", "Ship draught", "M", "jsmea_voy/DeadweightMeasurement/Draft"),
    "rpm": Element("IMO0617", "Speed propeller", "RPM", "jsmea_voy/VoyageInformation/PropellerRPM"),
    "remarks": Element("IMO0604", "Voyage remarks", "Text", "jsmea_voy/VoyageInformation/Remarks"),
}

# Header elements added to every exported noon report
EVENT_TYPE = Element("IMO0597", "Event type, coded", "EVXX", "jsmea_voy/VoyageInformation/EventType")
OPERATION_TYPE = Element("IMO0598", "Operation type, coded", "OPXX", "jsmea_voy/VoyageInformation/OperationType")
REPORT_TYPE = Element("IMO0879", "Performance report type, coded", "code", "jsmea_voy/VoyageInformation/ReportType")
SHIP_NAME = Element("IMO0142", "Ship name", "Text", "jsmea_nav/ShipInformation/ShipName")
CO2_TTW = Element("IMO0885", "Total CO2 (tank-to-wake)", "TNE", "jsmea_voy/Consumption/Emissions/TotalCO2TankWake")

EV_NOON_SEA = "EV16"  # Table 1: Noon (Position) - Sea passage
OP_SAILING = "OP01"  # Table 2: Sailing
OP_DRIFTING = "OP21"  # Table 2: Drifting
REPORT_NOON = "1"  # IMO0879 code list: Noon data report

# Table 3, code list of fuel types (IMO0654)
FUEL_CODES: dict[str, int] = {
    "HFO": 3,
    "LFO": 5,
    "LNG": 6,
    "LPG": 9,
    "LSHFO": 12,
    "LSLFO": 13,
    "LSMGO": 14,
    "MDO": 15,
    "METHANOL": 16,
    "MGO": 17,
    "VLSFO": 23,
}
FUEL_NAMES = {v: k for k, v in FUEL_CODES.items()}

# Sparks fields with no SVD V2 element (kept, but marked as extensions in exports)
EXTENSIONS = {
    "wave_height_m": "Significant wave height (m). SVD V2 has swell height (IMO0635), which is not the same quantity.",
    "me_load_pct": "Main engine load as % of MCR. SVD V2 has no main-engine load element.",
    "leg_status": "Laden or ballast condition.",
}

IMO_TO_FIELD = {e.imo: f for f, e in FIELDS.items()}


def position(value: float | None, report_time: str, is_lat: bool) -> str | None:
    """SVD position: 'HHMMSS.SS,DDMM.MMMMM,N' (lat) or 'HHMMSS.SS,DDDMM.MMMMM,E' (lon), time in UTC."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    hemi = ("N" if value >= 0 else "S") if is_lat else ("E" if value >= 0 else "W")
    v = abs(float(value))
    deg = int(v)
    minutes = (v - deg) * 60
    width = 2 if is_lat else 3
    return f"{report_time},{deg:0{width}d}{minutes:08.5f},{hemi}"


def parse_position(text: str) -> float:
    """Inverse of position(): accepts 'HHMMSS.SS,DDMM.MMMMM,N' or a plain decimal number."""
    s = str(text).strip()
    if "," not in s:
        return float(s)
    _, coord, hemi = s.split(",")
    head, frac = coord.split(".") if "." in coord else (coord, "0")
    deg, mins = int(head[:-2] or 0), float(head[-2:] + "." + frac)
    v = deg + mins / 60
    return -v if hemi.strip().upper() in ("S", "W") else v


def _fmt(v: Any) -> str | None:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    if isinstance(v, float):
        return f"{v:.3f}".rstrip("0").rstrip(".")
    return str(v)


def report_elements(r: dict[str, Any], ship_name: str, co2_t: float | None = None) -> list[tuple[Element, str]]:
    """One noon report as (SVD element, value) pairs, in the order of the SVD sheet."""
    # Noon reports are dated by ship's day; Sparks stores no time zone, so 12:00 UTC is assumed.
    date = str(r["report_date"])[:10]
    stamp, hhmmss = f"{date}T12:00:00Z", "120000.00"
    drifting = "drifting" in str(r.get("remark_labels") or "")
    out: list[tuple[Element, str | None]] = [
        (EVENT_TYPE, EV_NOON_SEA),
        (OPERATION_TYPE, OP_DRIFTING if drifting else OP_SAILING),
        (REPORT_TYPE, REPORT_NOON),
        (SHIP_NAME, ship_name),
        (FIELDS["voyage_id"], _fmt(r.get("voyage_id"))),
        (FIELDS["report_date"], stamp),
        (FIELDS["steaming_hours"], _fmt(r.get("steaming_hours"))),
        (FIELDS["lat"], position(r.get("lat"), hhmmss, True)),
        (FIELDS["lon"], position(r.get("lon"), hhmmss, False)),
        (FIELDS["distance_nm"], _fmt(r.get("distance_nm"))),
        (FIELDS["speed_kn"], _fmt(r.get("speed_kn"))),
        (FIELDS["rpm"], _fmt(r.get("rpm"))),
        (FIELDS["draft_mean_m"], _fmt(r.get("draft_mean_m"))),
        (FIELDS["beaufort"], _fmt(r.get("beaufort"))),
        (FIELDS["me_fuel_t"], _fmt(r.get("me_fuel_t"))),
        (FIELDS["fuel_type"], _fmt(FUEL_CODES.get(str(r.get("fuel_type") or "").upper()))),
        (FIELDS["ae_fuel_t"], _fmt(r.get("ae_fuel_t"))),
        (FIELDS["bunkers_received_t"], _fmt(r.get("bunkers_received_t"))),
        (FIELDS["rob_t"], _fmt(r.get("rob_t"))),
        (CO2_TTW, _fmt(co2_t)),
        (FIELDS["remarks"], _fmt(r.get("remarks"))),
    ]
    return [(e, v) for e, v in out if v not in (None, "")]


def to_xml(reports: list[dict[str, Any]], ship_name: str, co2: dict[int, float] | None = None) -> str:
    """SVD noon reports as XML. Each element carries its IMO data number, ISO 19848 path and unit,
    mirroring the columns of the SVD XML Data Collection Template (no XSD is published with it)."""
    root = ET.Element("SVDNoonReports", {"standard": SVD_VERSION, "generator": "Sparks"})
    for r in reports:
        rep = ET.SubElement(root, "NoonReport", {"reportId": str(r.get("report_id", ""))})
        for el, val in report_elements(r, ship_name, (co2 or {}).get(int(r.get("report_id") or 0))):
            node = ET.SubElement(
                rep, "DataElement", {"imo": el.imo, "iso19848": el.iso, "unit": el.unit, "name": el.name}
            )
            node.text = val
        ext = {k: _fmt(r.get(k)) for k in EXTENSIONS if _fmt(r.get(k)) is not None}
        if ext:
            x = ET.SubElement(rep, "SparksExtensions")
            for k, v in ext.items():
                ET.SubElement(x, k).text = v
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def from_svd_columns(rec: dict[str, Any]) -> dict[str, Any]:
    """Rename SVD-style CSV headers (IMO numbers, or 'IMO0333 Speed over ground') to Sparks columns
    and convert SVD-formatted values (positions, date-times, fuel codes)."""
    out: dict[str, Any] = {}
    for k, v in rec.items():
        key = str(k).strip()
        imo = key.split()[0].upper() if key[:3].upper() == "IMO" else None
        field = IMO_TO_FIELD.get(imo) if imo else None
        if field is None:
            out[key] = v
            continue
        if v in (None, ""):
            out[field] = v
        elif field in ("lat", "lon"):
            out[field] = str(round(parse_position(v), 5))
        elif field == "report_date":
            out[field] = str(v)[:10]
        elif field == "fuel_type" and str(v).strip().isdigit():
            out[field] = FUEL_NAMES.get(int(v), str(v))
        else:
            out[field] = v
    return out


def mapping_table() -> list[dict[str, str]]:
    rows = [{"field": f, "imo": e.imo, "element": e.name, "unit": e.unit, "iso19848": e.iso} for f, e in FIELDS.items()]
    rows += [
        {"field": f, "imo": "—", "element": why, "unit": "", "iso19848": "Sparks extension"}
        for f, why in EXTENSIONS.items()
    ]
    return rows
