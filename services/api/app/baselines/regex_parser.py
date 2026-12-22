"""Hand-written regex parser for telex-style noon reports (style 1 only).

It exists as a baseline: the evals show where the LLM parser beats it.
"""

from __future__ import annotations

import re
from typing import Any

PATTERNS = {
    "date_text": r"NOON RPT (\d{2}/\d{2})",
    "position_text": r"POSN (\d{2}-\d{2}\.\d[NS] \d{3}-\d{2}\.\d[EW])",
    "distance_nm": r"DIST (\d+(?:\.\d+)?)NM",
    "steaming_hours": r"STMG HRS (\d+(?:\.\d+)?)",
    "speed_kn": r"AVG SPD (\d+(?:\.\d+)?)KN",
    "me_fuel_t": r"ME FO (-?\d+(?:\.\d+)?)MT",
    "ae_fuel_t": r"\bAE (\d+(?:\.\d+)?)",
    "rob_t": r"ROB [A-Z]+ (\d+(?:\.\d+)?)",
    "bunkers_received_t": r"BNKRS RCVD (\d+(?:\.\d+)?)",
    "beaufort": r"\bBF (\d+)",
    "wave_height_m": r"SWELL (\d+(?:\.\d+)?)M",
    "draft_mean_m": r"DRFT (\d+(?:\.\d+)?)M",
    "me_load_pct": r"ME LOAD (\d+(?:\.\d+)?)PCT",
    "rpm": r"RPM (\d+(?:\.\d+)?)",
    "remarks": r"RMKS: (.*)",
    "voyage_id": r"SUBJ: (V\d{2})",
    "fuel_type": r"ROB ([A-Z]+) ",
}


def parse(email: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, rx in PATTERNS.items():
        m = re.search(rx, email)
        if not m:
            out[k] = None
            continue
        v = m.group(1)
        if k in ("date_text", "position_text", "remarks", "voyage_id", "fuel_type"):
            out[k] = v.strip()
        else:
            out[k] = float(v)
    return out
