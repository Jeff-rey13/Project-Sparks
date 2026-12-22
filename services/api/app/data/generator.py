"""F0: synthetic noon-report generator.

Produces physically plausible daily noon reports for one Supramax bulk carrier,
plus hidden ground truth (fuel model terms, injected errors, remark causes) used
by the tests and the evaluation suite.

Usage:
    python -m app.data.generator --seed 42 --days 180 [--out ../../data]
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from app.data import text

HERE = Path(__file__).resolve().parent
DEFAULT_CONFIG = HERE / "generator_config.yaml"
DEFAULT_OUT = HERE.parents[3] / "data"

WAVE_BY_BF = [0.1, 0.2, 0.5, 0.9, 1.4, 2.2, 3.2, 4.6, 6.2, 8.0, 10.0, 12.5, 14.0]

REPORT_COLUMNS = [
    "report_id",
    "source",
    "report_date",
    "voyage_id",
    "leg_status",
    "lat",
    "lon",
    "distance_nm",
    "steaming_hours",
    "speed_kn",
    "me_fuel_t",
    "ae_fuel_t",
    "fuel_type",
    "rob_t",
    "bunkers_received_t",
    "beaufort",
    "wave_height_m",
    "draft_mean_m",
    "me_load_pct",
    "rpm",
    "remarks",
]


def load_config(path: Path = DEFAULT_CONFIG) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        cfg: dict[str, Any] = yaml.safe_load(f)
    with open(HERE / cfg["ship_file"], encoding="utf-8") as f:
        cfg["ship"] = json.load(f)
    return cfg


def haversine_nm(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 3440.065 * math.asin(math.sqrt(h))


@dataclass
class Route:
    points: list[tuple[float, float]]
    cum: list[float] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.cum = [0.0]
        for a, b in zip(self.points, self.points[1:], strict=False):
            self.cum.append(self.cum[-1] + haversine_nm(a, b))

    @property
    def length(self) -> float:
        return self.cum[-1]

    def position(self, d: float) -> tuple[float, float]:
        d = min(max(d, 0.0), self.length)
        for i in range(1, len(self.cum)):
            if d <= self.cum[i]:
                seg = self.cum[i] - self.cum[i - 1] or 1.0
                t = (d - self.cum[i - 1]) / seg
                a, b = self.points[i - 1], self.points[i]
                return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
        return self.points[-1]


@dataclass
class Generated:
    reports: pd.DataFrame
    voyages: pd.DataFrame
    events: pd.DataFrame
    errors: pd.DataFrame
    remarks: pd.DataFrame
    truth: pd.DataFrame
    emails: dict[int, str]
    email_styles: dict[int, str]
    ship: dict[str, Any]
    config: dict[str, Any]


def fuel_terms(cfg: dict[str, Any], speed: float, laden: bool, bf: int, fouling: float) -> dict[str, float]:
    fm = cfg["fuel_model"]
    base = fm["k"] * speed**3 * (1 + (fm["laden_factor"] if laden else 0.0))
    weather = fm["weather_coeff"] * max(0, bf - 3) ** fm["weather_exp"]
    return {"base": base, "weather_penalty": weather, "fouling_penalty": fouling}


def generate(seed: int = 42, days: int | None = None, cfg: dict[str, Any] | None = None) -> Generated:
    cfg = cfg or load_config()
    days = days or int(cfg["days"])
    rng = np.random.default_rng(seed)
    start = date.fromisoformat(cfg["start_date"])
    fm, aux, ev, causes = cfg["fuel_model"], cfg["auxiliary"], cfg["events"], cfg["causes"]
    ship = cfg["ship"]

    rows: list[dict[str, Any]] = []
    truth: list[dict[str, Any]] = []
    voyages: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []

    day = 0
    rob = float(cfg["rob"]["initial_t"])
    pending_bunkers = 0.0
    fouling_origin_day = 0
    fouling_level0 = float(fm["fouling_initial"])
    cleaned = False
    storm_left = int(ev["storm_days"])
    bf_state = float(cfg["weather"]["beaufort_mean"])
    vi = 0

    def fouling_at(d: int) -> float:
        return float(fouling_level0 + fm["fouling_rate_per_day"] * (d - fouling_origin_day))

    while day < days:
        vdef = cfg["voyages"][vi % len(cfg["voyages"])]
        voyage_id = f"V{vi + 1:02d}"
        laden = vdef["condition"] == "laden"
        key = f"{vdef['from']}|{vdef['to']}"
        pts = [tuple(cfg["ports"][vdef["from"]])]
        pts += [tuple(p) for p in cfg["waypoints"].get(key, [])]
        pts += [tuple(cfg["ports"][vdef["to"]])]
        route = Route([(float(a), float(b)) for a, b in pts])

        slow = voyage_id == causes["slow_steaming_voyage"]
        if slow:
            order_speed = float(rng.uniform(*cfg["speeds"]["slow_steaming_kn"]))
        else:
            rng_key = "laden_kn" if laden else "ballast_kn"
            order_speed = float(rng.uniform(*cfg["speeds"][rng_key]))

        v_start = day
        sailed = 0.0
        sea_day_idx = 0
        est_days = route.length / (order_speed * 24)
        while sailed < route.length - 0.5 and day < days:
            # --- weather (AR(1) Beaufort, storm override) ---
            w = cfg["weather"]
            bf_state = (
                w["beaufort_mean"]
                + w["beaufort_ar"] * (bf_state - w["beaufort_mean"])
                + rng.normal(0, w["beaufort_sd"])
            )
            bf = int(np.clip(round(bf_state), 1, 6))
            in_storm = False
            if day >= ev["storm_start_day"] and storm_left > 0:
                in_storm = True
                bf = int(rng.integers(ev["storm_beaufort"][0], ev["storm_beaufort"][1] + 1))
                storm_left -= 1
                if storm_left == int(ev["storm_days"]) - 1:
                    events.append({"date": start + timedelta(days=day), "type": "storm", "source": "ground_truth"})

            hours = 24.0
            if rng.random() < cfg["timezone_change_prob"]:
                hours = 23.0 if rng.random() < 0.5 else 25.0

            labels: list[str] = []
            affected = 0.0
            speed = order_speed * (1 - 0.012 * max(0, bf - 4) ** 1.4)
            cause_fuel = 1.0
            steam_h = hours
            if bf >= 6:
                labels.append("weather")
                affected = hours
            if slow:
                labels.append("slow_steaming")
                affected = max(affected, hours)
            first_or_last = sea_day_idx == 0 or (sea_day_idx + 1 >= est_days - 0.5)
            r = rng.random()
            if not in_storm and r < causes["engine_prob"]:
                h = float(rng.integers(causes["engine_hours"][0], causes["engine_hours"][1] + 1))
                speed *= 1 - 0.35 * h / 24
                cause_fuel = 1 + float(rng.uniform(*causes["engine_fuel_penalty"]))
                labels.append("engine")
                affected = max(affected, h)
            elif not in_storm and r < causes["engine_prob"] + causes["drifting_prob"] and not first_or_last:
                h = float(rng.integers(causes["drifting_hours"][0], causes["drifting_hours"][1] + 1))
                steam_h = hours - h
                labels.append("drifting")
                affected = max(affected, h)
            elif first_or_last and rng.random() < causes["passage_prob_near_port"]:
                h = float(rng.integers(causes["passage_hours"][0], causes["passage_hours"][1] + 1))
                speed *= 1 - 0.3 * h / 24
                labels.append("passage")
                affected = max(affected, h)
            if not labels:
                labels = ["none"]

            dist = speed * steam_h
            remaining = route.length - sailed
            if dist >= remaining or remaining - dist < speed * 3:
                # arrival day: shorter steaming time
                dist = remaining
                steam_h = max(2.0, round(dist / speed * 2) / 2)
            dist_r = float(round(dist))
            if dist_r <= 0:
                break
            steam_h = round(steam_h, 1)
            speed_rep = round(dist_r / steam_h, 1)

            fouling = fouling_at(day)
            terms = fuel_terms(cfg, speed_rep, laden, bf, fouling)
            noise = float(rng.normal(1, fm["noise_sd"]))
            fuel_24h = terms["base"] * (1 + terms["weather_penalty"] + fouling) * noise * cause_fuel
            me_fuel = round(fuel_24h * steam_h / 24, 1)
            ae_fuel = round(float(rng.uniform(*aux["ae_fuel_sea_t"])) * hours / 24, 1)

            bunkers = pending_bunkers
            rob = round(rob + bunkers - me_fuel - ae_fuel, 1)
            pending_bunkers = 0.0

            sailed += dist_r
            lat, lon = route.position(sailed)
            power_kw = fuel_24h * 1e6 / (aux["sfoc_g_per_kwh"] * 24)
            load = float(np.clip(power_kw / ship["mcr_kw"] * 100 * rng.normal(1, 0.015), 15, 100))
            rpm = aux["mcr_rpm"] * (load / 100) ** (1 / 3)
            draft = cfg["drafts"]["laden_m" if laden else "ballast_m"] + rng.normal(0, cfg["drafts"]["sd_m"])
            wave = WAVE_BY_BF[bf] * float(rng.uniform(0.85, 1.15))
            d = start + timedelta(days=day)

            rows.append(
                {
                    "source": "sample",
                    "report_date": d,
                    "voyage_id": voyage_id,
                    "leg_status": "laden" if laden else "ballast",
                    "lat": round(lat, 2),
                    "lon": round(lon, 2),
                    "distance_nm": dist_r,
                    "steaming_hours": steam_h,
                    "speed_kn": speed_rep,
                    "me_fuel_t": me_fuel,
                    "ae_fuel_t": ae_fuel,
                    "fuel_type": ship["fuel_type"],
                    "rob_t": rob,
                    "bunkers_received_t": round(bunkers, 1),
                    "beaufort": bf,
                    "wave_height_m": round(wave, 1),
                    "draft_mean_m": round(float(draft), 2),
                    "me_load_pct": round(load, 1),
                    "rpm": round(rpm, 1),
                    "remarks": "",
                }
            )
            truth.append(
                {
                    "report_date": d,
                    "base_fuel_t_per_day": terms["base"],
                    "weather_penalty": terms["weather_penalty"],
                    "fouling_penalty": fouling,
                    "cause_fuel_factor": cause_fuel,
                    "noise": noise,
                    "true_fuel_24h": fuel_24h,
                    "labels": ";".join(labels),
                    "affected_hours": affected,
                    "in_storm": in_storm,
                }
            )
            day += 1
            sea_day_idx += 1

        voyages.append(
            {
                "voyage_id": voyage_id,
                "from_port": vdef["from"],
                "to_port": vdef["to"],
                "start_date": start + timedelta(days=v_start),
                "end_date": start + timedelta(days=max(v_start, day - 1)),
                "condition": vdef["condition"],
                "cargo_t": vdef["cargo_t"],
            }
        )

        # --- port stay (no noon reports) ---
        stay = int(rng.integers(cfg["port_stay_days"][0], cfg["port_stay_days"][1] + 1))
        if not cleaned and day + stay > ev["hull_cleaning_day"] - 4 and day < days:
            cleaned = True
            clean_day = day + 1
            fouling_level0 = float(fm["fouling_after_cleaning"])
            fouling_origin_day = clean_day
            events.append(
                {"date": start + timedelta(days=clean_day), "type": "hull_cleaning", "source": "ground_truth"}
            )
        rob -= round(3.0 * stay, 1)
        if rob < cfg["rob"]["bunker_threshold_t"]:
            pending_bunkers = float(cfg["rob"]["bunker_qty_t"])
        day += stay
        vi += 1

    reports = pd.DataFrame(rows)
    truth_df = pd.DataFrame(truth)

    # --- remarks (text depends on cause + numbers) ---
    remark_rng = np.random.default_rng(seed + 1)
    reports["remarks"] = [
        text.render_remark(remark_rng, t["labels"].split(";"), t["affected_hours"], r)
        for r, t in zip(reports.to_dict("records"), truth_df.to_dict("records"), strict=True)
    ]

    reports, errors = inject_errors(reports, truth_df, cfg, np.random.default_rng(seed + 2))
    reports.insert(0, "report_id", range(1, len(reports) + 1))
    reports = reports[REPORT_COLUMNS]

    # map truth & errors onto final report ids (duplicates share their original's truth)
    truth_df = truth_df.merge(reports[["report_id", "report_date"]].drop_duplicates("report_date"), on="report_date")
    remarks_gt = truth_df[["report_id", "labels", "affected_hours"]].copy()

    # --- emails: one master style per voyage ---
    email_rng = np.random.default_rng(seed + 3)
    vids = sorted(reports["voyage_id"].unique())
    style_by_voyage = {v: text.STYLES[i % len(text.STYLES)] for i, v in enumerate(vids)}
    emails: dict[int, str] = {}
    styles: dict[int, str] = {}
    for rec in reports.to_dict("records"):
        st = style_by_voyage[rec["voyage_id"]]
        emails[int(rec["report_id"])] = text.render_email(email_rng, st, rec, ship["name"])
        styles[int(rec["report_id"])] = st

    return Generated(
        reports=reports,
        voyages=pd.DataFrame(voyages),
        events=pd.DataFrame(events),
        errors=errors,
        remarks=remarks_gt,
        truth=truth_df,
        emails=emails,
        email_styles=styles,
        ship=ship,
        config=cfg,
    )


def inject_errors(
    reports: pd.DataFrame, truth: pd.DataFrame, cfg: dict[str, Any], rng: np.random.Generator
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Inject ~rate of rows with one error each. Returns (reports, errors) where errors
    references rows by their final position (report_id is assigned after insertion)."""
    n = len(reports)
    n_err = max(len(cfg["errors"]["types"]), round(cfg["errors"]["rate"] * n))
    types = list(cfg["errors"]["types"])
    plan = [types[i % len(types)] for i in range(n_err)]
    rng.shuffle(plan)

    dates = pd.to_datetime(reports["report_date"])
    consecutive_prev = (dates.diff().dt.days == 1).to_numpy()
    blocked: set[int] = set()
    chosen: list[tuple[int, str]] = []
    candidates = list(range(1, n - 1))
    rng.shuffle(candidates)
    for etype in plan:
        for idx in candidates:
            if idx in blocked:
                continue
            if etype == "E-ROB" and not consecutive_prev[idx]:
                continue
            chosen.append((idx, etype))
            blocked.update({idx - 1, idx, idx + 1})
            break

    df = reports.copy()
    df = df.astype({"distance_nm": float, "steaming_hours": float, "me_fuel_t": float, "rob_t": float})
    df = df.astype(object)
    details: dict[int, tuple[str, str]] = {}
    dup_after: list[int] = []
    for idx, etype in chosen:
        if etype == "E-DEC":
            field_ = "me_fuel_t"
            df.at[idx, field_] = round(float(df.at[idx, field_]) * 10, 1)
            details[idx] = (etype, f"{field_} x10")
        elif etype == "E-SPD":
            f = float(rng.choice([-1, 1])) * float(rng.uniform(0.10, 0.16))
            df.at[idx, "speed_kn"] = round(float(df.at[idx, "speed_kn"]) * (1 + f), 1)
            details[idx] = (etype, f"speed_kn {f:+.0%}")
        elif etype == "E-MISS":
            field_ = str(rng.choice(["speed_kn", "me_fuel_t", "rob_t", "distance_nm", "beaufort"]))
            df.at[idx, field_] = None
            details[idx] = (etype, f"{field_} missing")
        elif etype == "E-NEG":
            field_ = str(rng.choice(["distance_nm", "steaming_hours", "me_fuel_t"]))
            val = float(df.at[idx, field_])
            df.at[idx, field_] = 0.0 if rng.random() < 0.4 else -val
            details[idx] = (etype, f"{field_} non-positive")
        elif etype == "E-ROB":
            delta = float(rng.choice([-1, 1])) * float(rng.uniform(15, 80))
            df.at[idx, "rob_t"] = round(float(df.at[idx, "rob_t"]) + delta, 1)
            details[idx] = (etype, f"rob_t {delta:+.1f}")
        elif etype == "E-DUP":
            dup_after.append(idx)
            details[idx] = (etype, "duplicate report date")

    # build final order with duplicates inserted right after their original
    out_rows: list[dict[str, Any]] = []
    err_rows: list[dict[str, Any]] = []
    for i, rec in enumerate(df.to_dict("records")):
        out_rows.append(rec)
        if i in details and details[i][0] != "E-DUP":
            err_rows.append({"position": len(out_rows), "error_id": details[i][0], "detail": details[i][1]})
        if i in dup_after:
            out_rows.append(dict(rec))
            err_rows.append({"position": len(out_rows), "error_id": "E-DUP", "detail": "duplicate report date"})
    errors = pd.DataFrame(err_rows).rename(columns={"position": "report_id"})
    return pd.DataFrame(out_rows), errors


def write_outputs(g: Generated, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "emails").mkdir(exist_ok=True)
    for f in (out / "emails").glob("*.txt"):
        f.unlink()
    g.reports.to_csv(out / "noon_reports.csv", index=False)
    g.voyages.to_csv(out / "voyages.csv", index=False)
    g.events.to_csv(out / "ground_truth_events.csv", index=False)
    g.errors.to_csv(out / "ground_truth_errors.csv", index=False)
    g.remarks.to_csv(out / "ground_truth_remarks.csv", index=False)
    g.truth.to_csv(out / "ground_truth_daily.csv", index=False)
    pd.DataFrame([{"report_id": k, "style": v} for k, v in g.email_styles.items()]).to_csv(
        out / "email_styles.csv", index=False
    )
    for rid, body in g.emails.items():
        (out / "emails" / f"{rid:04d}.txt").write_text(body, encoding="utf-8")
    (out / "ship.json").write_text(json.dumps(g.ship, indent=2), encoding="utf-8")


def main() -> None:
    p = argparse.ArgumentParser(description="Generate synthetic noon reports")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--days", type=int, default=180)
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    a = p.parse_args()
    g = generate(seed=a.seed, days=a.days)
    write_outputs(g, a.out)
    print(
        f"{len(g.reports)} reports, {len(g.voyages)} voyages, "
        f"{len(g.errors)} injected errors, {len(g.emails)} emails -> {a.out}"
    )


if __name__ == "__main__":
    main()
