"""Free-text rendering for the generator: master's remarks and noon-report emails.

Remarks match a hidden cause label (L2 ground truth). Emails come in four master
styles (L1 ground truth is the structured row the email was rendered from).
"""

from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np

STYLES = ["telex", "keyvalue", "narrative", "table"]
CAUSES = ["weather", "engine", "drifting", "slow_steaming", "passage", "none"]

SWELL_DIRS = ["NE", "SW", "SE", "NW", "E", "W", "S", "N", "ENE", "WSW"]
STRAITS = ["Sunda Strait", "Lombok Strait", "Singapore Strait", "Taiwan Strait", "Makassar Strait"]
ME_PARTS = [
    "No.3 fuel pump",
    "No.2 fuel valve",
    "No.5 exhaust valve",
    "No.1 cyl lub quill",
    "aux blower",
    "No.4 fuel injector",
    "scavenge air cooler",
    "ME governor actuator",
]

REMARKS: dict[str, list[str]] = {
    "weather": [
        "Vsl pitching hvy in {dir} swell, speed reduced.",
        "Heavy weather from {dir}, BF{bf}, rough sea. Speed reduced to ease vessel motion.",
        "Rough seas and {dir}ly swell {wave}m, vsl rolling heavily, eng load adjusted.",
        "Adverse wx: wind {dir} force {bf}, hvy swell. Speed reduced for safety.",
        "Strong {dir} winds and high swell, vessel shipping seas on deck, speed reduced.",
        "Wx deteriorated overnight, {dir} wind BF{bf}. Vsl labouring, reduced RPM.",
        "Encountering heavy {dir} swell, pitching and slamming, speed adjusted.",
        "Monsoon conditions, {dir} wind force {bf}, rough to very rough sea.",
    ],
    "engine": [
        "ME {part} changed {t0}-{t1}, RPM reduced.",
        "ME running at reduced RPM {t0}-{t1} LT due to {part} renewal.",
        "Stopped ME {t0}-{t1} for {part} overhaul, resumed passage.",
        "Engine trouble: {part} leaking, reduced speed {h} hrs while repairs carried out.",
        "M/E slowed down {t0}-{t1} hrs to replace {part}.",
        "Tech issue w/ {part}, ME rpm reduced approx {h} hrs, now normal.",
        "ME derated {t0} to {t1} for {part} inspection and repair.",
    ],
    "drifting": [
        "Drifting awaiting berth since {t0}LT.",
        "Vsl drifting off port limits awaiting orders from {t0} hrs.",
        "Stopped engines and drifting {h} hrs awaiting pilot/berthing prospects.",
        "Drifting since {t0} LT as per agents advice, berth congestion.",
        "ME stopped {t0}, vsl drifting awaiting charterers' orders.",
        "Drifted approx {h} hrs waiting for cargo readiness.",
    ],
    "slow_steaming": [
        "Slow steaming as per charterers' instructions.",
        "Proceeding at eco speed per Chrts orders.",
        "Reduced speed on charterers' request (slow steaming).",
        "Vsl slow steaming as instructed by Chrts to meet laycan.",
        "Eco-speed maintained per voyage instructions.",
        "Speed reduced per charterers, slow steaming in force.",
    ],
    "passage": [
        "{strait} transit, reduced speed {h} hrs for traffic.",
        "Transited {strait}, manoeuvring speed approx {h} hrs.",
        "Reduced speed in {strait} TSS for {h} hrs due heavy traffic.",
        "Passage through {strait} with pilot onboard, speed reduced.",
        "Navigating {strait}, dense traffic, speed adjusted {t0}-{t1}.",
    ],
    "none": [
        "Nil.",
        "All well onboard.",
        "No remarks.",
        "Vsl proceeding normally.",
        "Nothing to report.",
        "All in order, proceeding as per voyage plan.",
        "Nil remarks, all OK.",
        "Fair wx, vsl proceeding at service speed.",
    ],
}


def _typo(rng: np.random.Generator, s: str, p: float = 0.12) -> str:
    """Occasionally swap two adjacent letters in one alphabetic word."""
    if rng.random() > p:
        return s
    words = s.split(" ")
    idx = [i for i, w in enumerate(words) if w.isalpha() and len(w) > 4]
    if not idx:
        return s
    i = int(rng.choice(idx))
    w = words[i]
    j = int(rng.integers(1, len(w) - 2))
    words[i] = w[:j] + w[j + 1] + w[j] + w[j + 2 :]
    return " ".join(words)


def render_remark(rng: np.random.Generator, labels: list[str], hours: float, row: dict[str, Any]) -> str:
    parts: list[str] = []
    h = int(round(hours)) or 1
    t0h = int(rng.integers(0, 24 - min(h, 23)))
    t0 = f"{t0h:02d}{int(rng.choice([0, 30])):02d}"
    t1 = f"{(t0h + h) % 24:02d}{t0[2:]}"
    fill = {
        "dir": str(rng.choice(SWELL_DIRS)),
        "bf": row.get("beaufort", 6),
        "wave": row.get("wave_height_m", 3),
        "part": str(rng.choice(ME_PARTS)),
        "t0": t0,
        "t1": t1,
        "h": h,
        "strait": str(rng.choice(STRAITS)),
    }
    for lab in labels:
        tpl = str(rng.choice(REMARKS[lab]))
        parts.append(_typo(rng, tpl.format(**fill)))
    return " ".join(parts)


# ---------------- email rendering ----------------


def _fmt_date(rng: np.random.Generator, d: date) -> str:
    choice = int(rng.integers(0, 4))
    if choice == 0:
        return d.strftime("%d/%m")
    if choice == 1:
        return d.strftime("%d-%b")
    if choice == 2:
        return d.isoformat()
    return d.strftime("%d %B %Y")


def _degmin(v: float, pos: str, neg: str, width: int) -> str:
    hemi = pos if v >= 0 else neg
    a = abs(v)
    deg = int(a)
    minutes = (a - deg) * 60
    return f"{deg:0{width}d}-{minutes:04.1f}{hemi}"


def _num(v: Any, nd: int = 1) -> str:
    if v is None:
        return ""
    f = float(v)
    if nd == 0:
        return f"{f:.0f}"
    return f"{f:.{nd}f}"


def _has(row: dict[str, Any], k: str) -> bool:
    v = row.get(k)
    return v is not None and not (isinstance(v, float) and v != v)


def render_email(rng: np.random.Generator, style: str, row: dict[str, Any], ship: str) -> str:
    d = row["report_date"]
    if not isinstance(d, date):
        d = date.fromisoformat(str(d)[:10])
    unit = str(rng.choice(["MT", "mt", "t", "tons"]))
    subj_date = _fmt_date(rng, d)
    lat, lon = float(row["lat"]), float(row["lon"])
    remarks = row.get("remarks") or "Nil"
    voy = row["voyage_id"]
    if style == "telex":
        return _telex(row, ship, d, lat, lon, remarks, voy)
    if style == "keyvalue":
        return _keyvalue(rng, row, ship, subj_date, lat, lon, remarks, voy, unit)
    if style == "narrative":
        return _narrative(rng, row, ship, subj_date, lat, lon, remarks, voy)
    return _table(rng, row, ship, d, lat, lon, remarks, voy)


def _telex(row: dict[str, Any], ship: str, d: date, lat: float, lon: float, rmk: str, voy: str) -> str:
    seg = [f"NOON RPT {d.strftime('%d/%m')}", f"POSN {_degmin(lat, 'N', 'S', 2)} {_degmin(lon, 'E', 'W', 3)}"]
    if _has(row, "distance_nm"):
        seg.append(f"DIST {_num(row['distance_nm'], 0)}NM")
    if _has(row, "steaming_hours"):
        seg.append(f"STMG HRS {_num(row['steaming_hours'])}")
    if _has(row, "speed_kn"):
        seg.append(f"AVG SPD {_num(row['speed_kn'])}KN")
    if _has(row, "me_fuel_t"):
        seg.append(f"ME FO {_num(row['me_fuel_t'])}MT")
    if _has(row, "ae_fuel_t"):
        seg.append(f"AE {_num(row['ae_fuel_t'])}")
    if _has(row, "rob_t"):
        seg.append(f"ROB {row['fuel_type']} {_num(row['rob_t'])}")
    if _has(row, "bunkers_received_t") and float(row["bunkers_received_t"]) > 0:
        seg.append(f"BNKRS RCVD {_num(row['bunkers_received_t'])}")
    if _has(row, "beaufort"):
        seg.append(f"BF {_num(row['beaufort'], 0)}")
    seg.append(f"SWELL {_num(row['wave_height_m'])}M")
    seg.append(f"DRFT {_num(row['draft_mean_m'], 2)}M")
    seg.append(f"ME LOAD {_num(row['me_load_pct'])}PCT RPM {_num(row['rpm'])}")
    body = " ".join(seg) + f"\nRMKS: {rmk.upper()}"
    return f"FM: MASTER {ship.upper()}\nTO: OPS\nSUBJ: {voy} NOON RPT\n\n{body}\nBRGDS MASTER\n"


def _keyvalue(
    rng: np.random.Generator,
    row: dict[str, Any],
    ship: str,
    ds: str,
    lat: float,
    lon: float,
    rmk: str,
    voy: str,
    unit: str,
) -> str:
    lines = [
        f"Vessel: {ship}",
        f"Voyage: {voy}",
        f"Date: {ds} (noon UTC)",
        f"Position: {abs(lat):.2f} {'N' if lat >= 0 else 'S'}, {abs(lon):.2f} {'E' if lon >= 0 else 'W'}",
    ]
    labels = {
        "distance_nm": ("Distance run", "nm", 0),
        "steaming_hours": ("Steaming hours", "hrs", 1),
        "speed_kn": ("Average speed", "kn", 1),
        "me_fuel_t": ("ME consumption", unit, 1),
        "ae_fuel_t": ("AE consumption", unit, 1),
        "rob_t": (f"ROB {row['fuel_type']}", unit, 1),
        "beaufort": ("Wind force (BF)", "", 0),
        "wave_height_m": ("Swell", "m", 1),
        "draft_mean_m": ("Mean draft", "m", 2),
        "me_load_pct": ("ME load", "% MCR", 1),
        "rpm": ("RPM", "", 1),
    }
    for k, (lab, u, nd) in labels.items():
        if _has(row, k):
            lines.append(f"{lab}: {_num(row[k], nd)} {u}".rstrip())
    if _has(row, "bunkers_received_t") and float(row["bunkers_received_t"]) > 0:
        lines.append(f"Bunkers received: {_num(row['bunkers_received_t'])} {unit}")
    lines.append(f"Remarks: {rmk}")
    greet = str(rng.choice(["Good day,", "Dear Ops,", "Hello team,"]))
    return (
        f"Subject: Noon report {voy} {ds}\n\n{greet}\nPlease find today's noon report below.\n\n"
        + "\n".join(lines)
        + "\n\nBest regards,\nMaster\n"
    )


def _narrative(
    rng: np.random.Generator, row: dict[str, Any], ship: str, ds: str, lat: float, lon: float, rmk: str, voy: str
) -> str:
    s: list[str] = [
        f"Good day from {ship}.",
        f"At noon on {ds} our position was {_degmin(lat, 'N', 'S', 2)} {_degmin(lon, 'E', 'W', 3)}.",
    ]
    if _has(row, "distance_nm") and _has(row, "steaming_hours"):
        s.append(
            f"Since yesterday's noon we covered {_num(row['distance_nm'], 0)} miles in "
            f"{_num(row['steaming_hours'])} hours"
        )
        s[-1] += f" at an average of {_num(row['speed_kn'])} knots." if _has(row, "speed_kn") else "."
    elif _has(row, "distance_nm"):
        s.append(f"We covered {_num(row['distance_nm'], 0)} miles since last noon.")
    elif _has(row, "speed_kn"):
        s.append(f"Average speed was {_num(row['speed_kn'])} knots.")
    if _has(row, "me_fuel_t"):
        s.append(
            f"The main engine burned {_num(row['me_fuel_t'])} tonnes and the generators "
            f"{_num(row['ae_fuel_t'])} tonnes of {row['fuel_type']}."
        )
    else:
        s.append(f"Generators used {_num(row['ae_fuel_t'])} tonnes.")
    if _has(row, "rob_t"):
        s.append(f"Remaining on board is {_num(row['rob_t'])} tonnes.")
    if _has(row, "bunkers_received_t") and float(row["bunkers_received_t"]) > 0:
        s.append(f"We received {_num(row['bunkers_received_t'])} tonnes of bunkers before sailing.")
    if _has(row, "beaufort"):
        s.append(f"Wind was force {_num(row['beaufort'], 0)} with a {_num(row['wave_height_m'])} m swell.")
    s.append(
        f"Mean draft {_num(row['draft_mean_m'], 2)} m, engine load {_num(row['me_load_pct'])}% "
        f"at {_num(row['rpm'])} rpm."
    )
    s.append(f"Remarks: {rmk}")
    sign = str(rng.choice(["Kind regards, Master", "Rgds, Capt.", "Best wishes, Master"]))
    return f"Subject: {voy} noon {ds}\n\n" + " ".join(s) + f"\n\n{sign}\n"


def _table(
    rng: np.random.Generator, row: dict[str, Any], ship: str, d: date, lat: float, lon: float, rmk: str, voy: str
) -> str:
    ds = str(rng.choice([d.strftime("%d-%b-%Y"), d.strftime("%Y-%m-%d"), d.strftime("%d.%m.%y")]))

    def u() -> str:
        return str(rng.choice(["MT", "tons", "t", "mt"]))

    cells: list[tuple[str, str]] = [
        ("DATE", ds),
        ("LAT", f"{lat:.2f}"),
        ("LON", f"{lon:.2f}"),
    ]
    if _has(row, "distance_nm"):
        cells.append(("DIST(nm)", _num(row["distance_nm"], 0)))
    if _has(row, "steaming_hours"):
        cells.append(("HRS", _num(row["steaming_hours"])))
    if _has(row, "speed_kn"):
        cells.append(("SPD", _num(row["speed_kn"]) + " kts"))
    if _has(row, "me_fuel_t"):
        cells.append(("ME CONS", f"{_num(row['me_fuel_t'])} {u()}"))
    cells.append(("AE CONS", f"{_num(row['ae_fuel_t'])} {u()}"))
    if _has(row, "rob_t"):
        cells.append(("ROB", f"{_num(row['rob_t'])} {u()}"))
    if _has(row, "bunkers_received_t") and float(row["bunkers_received_t"]) > 0:
        cells.append(("BUNKERS", f"{_num(row['bunkers_received_t'])} {u()}"))
    if _has(row, "beaufort"):
        cells.append(("WIND", f"BF{_num(row['beaufort'], 0)}"))
    cells += [
        ("SWELL", f"{_num(row['wave_height_m'])}m"),
        ("DRAFT", f"{_num(row['draft_mean_m'], 2)}"),
        ("LOAD", f"{_num(row['me_load_pct'])}%"),
        ("RPM", _num(row["rpm"])),
    ]
    head = " | ".join(c[0] for c in cells)
    vals = " | ".join(c[1] for c in cells)
    return (
        f"{ship} - {voy} - noon rpt\n\n{head}\n{vals}\n\nrmks - {rmk}\n"
        f"{str(rng.choice(['sent from vsl', 'rgds/master', 'pls ack']))}\n"
    )
