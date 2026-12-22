"""F4: CO2 emissions and indicative carbon intensity (AER)."""

from __future__ import annotations

from typing import Any

import pandas as pd

# IMO CO2 conversion factors, t CO2 per t fuel (MEPC.364(79) / MARPOL Annex VI)
CF: dict[str, float] = {"HFO": 3.114, "VLSFO": 3.151, "LFO": 3.151, "MGO": 3.206, "MDO": 3.206}
AER_LABEL = "Indicative only, not an official CII rating."


def co2_t(fuel_t: float, fuel_type: str) -> float:
    return fuel_t * CF.get(fuel_type, CF["VLSFO"])


def daily_emissions(reports: pd.DataFrame, dwt: float) -> pd.DataFrame:
    df = reports.copy()
    fuel = df["me_fuel_t"].clip(lower=0).fillna(0) + df["ae_fuel_t"].clip(lower=0).fillna(0)
    df["fuel_total_t"] = fuel
    df["co2_t"] = [co2_t(f, ft) for f, ft in zip(fuel, df["fuel_type"].fillna("VLSFO"), strict=True)]
    dist = df["distance_nm"].where(df["distance_nm"] > 0)
    df["aer_g_per_dwt_nm"] = df["co2_t"] * 1e6 / (dwt * dist)
    return df


def by_voyage(daily: pd.DataFrame, dwt: float) -> list[dict[str, Any]]:
    out = []
    for vid, g in daily.groupby("voyage_id", sort=True):
        dist = float(g["distance_nm"].clip(lower=0).fillna(0).sum())
        co2 = float(g["co2_t"].sum())
        out.append(
            {
                "voyage_id": vid,
                "co2_t": round(co2, 1),
                "fuel_t": round(float(g["fuel_total_t"].sum()), 1),
                "distance_nm": round(dist, 0),
                "days": int(len(g)),
                "aer_g_per_dwt_nm": round(co2 * 1e6 / (dwt * dist), 2) if dist > 0 else None,
            }
        )
    return out
