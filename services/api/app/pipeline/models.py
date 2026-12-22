"""Pydantic models for noon reports and validation findings."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

Severity = Literal["error", "warning"]
Status = Literal["ok", "warning", "error"]

REQUIRED_FIELDS = [
    "report_date",
    "voyage_id",
    "lat",
    "lon",
    "distance_nm",
    "steaming_hours",
    "speed_kn",
    "me_fuel_t",
    "rob_t",
    "beaufort",
]

NUMERIC_FIELDS = [
    "lat",
    "lon",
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


class NoonReport(BaseModel):
    """One noon report. Numeric fields are optional so incomplete reports can be
    stored and flagged by V-003 instead of being rejected at the door."""

    report_id: int | None = None
    source: Literal["email", "csv", "sample"] = "sample"
    report_date: date
    voyage_id: str = Field(min_length=1, max_length=10)
    leg_status: Literal["laden", "ballast"]
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    distance_nm: float | None = None
    steaming_hours: float | None = Field(default=None, le=30)
    speed_kn: float | None = None
    me_fuel_t: float | None = None
    ae_fuel_t: float | None = None
    fuel_type: Literal["VLSFO", "MGO", "HFO"] = "VLSFO"
    rob_t: float | None = None
    bunkers_received_t: float | None = 0.0
    beaufort: int | None = Field(default=None, ge=0, le=12)
    wave_height_m: float | None = Field(default=None, ge=0, le=20)
    draft_mean_m: float | None = Field(default=None, ge=0, le=25)
    me_load_pct: float | None = Field(default=None, ge=0, le=110)
    rpm: float | None = Field(default=None, ge=0, le=200)
    remarks: str | None = Field(default="", max_length=2000)


class Finding(BaseModel):
    report_id: int
    rule_id: str
    severity: Severity
    message: str
    values: dict[str, Any] = Field(default_factory=dict)
