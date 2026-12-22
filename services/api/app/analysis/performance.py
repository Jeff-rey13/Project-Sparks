"""F3: baseline fuel model, excess fuel, fouling trend, change detection, anomalies.

Approach (details and reasons in docs/DECISIONS.md):

1. Calm-water baseline. Fuel per 24 h follows the cube law, so the baseline is a
   Ridge regression with no intercept on [speed^3, speed^3 * laden], fitted on
   clean calm days (status ok, BF <= 4, no operational remark) in the first 30
   days after drydock. Only ~10-20 days qualify, so richer feature sets overfit;
   a gradient-boosting model on the raw features is evaluated for comparison.
2. Holdout MAPE on clean calm days 30-60 days after drydock (the next period).
3. Weather. A Beaufort added-resistance term  1 + c * max(0, BF - 3)^1.5.
   c is fitted on the data (robust regression jointly with the fouling trend),
   not taken from the generator.
4. Hull cleaning = the best single downward step in a piecewise-linear fit of
   excess fuel; candidate split points are port calls (a hull is cleaned in port).
5. Fouling trend: Theil-Sen slope of excess fuel within each segment.
6. Anomalies: Isolation Forest on [excess %, speed, BF, ME load].
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import theilslopes
from sklearn.ensemble import GradientBoostingRegressor, IsolationForest
from sklearn.linear_model import HuberRegressor, Ridge

OPERATIONAL_LABELS = {"engine", "drifting", "slow_steaming"}
TRAIN_WINDOW_DAYS = 30
HOLDOUT_WINDOW_DAYS = 60
MIN_PORT_GAP_DAYS = 3


@dataclass
class PerformanceResult:
    daily: pd.DataFrame
    model: dict[str, Any]
    trend: dict[str, Any]
    events: list[dict[str, Any]]
    anomalies: pd.DataFrame
    v007: pd.DataFrame


def cube_features(df: pd.DataFrame) -> np.ndarray:
    s3 = df["speed_kn"].to_numpy(float) ** 3
    laden = (df["leg_status"] == "laden").to_numpy(float)
    return np.column_stack([s3, s3 * laden])


def raw_features(df: pd.DataFrame) -> np.ndarray:
    return np.column_stack(
        [
            df["speed_kn"],
            df["speed_kn"] ** 3,
            (df["leg_status"] == "laden").astype(float),
            df["beaufort"],
            df["draft_mean_m"].fillna(df["draft_mean_m"].median()),
        ]
    ).astype(float)


def weather_shape(bf: pd.Series | np.ndarray) -> np.ndarray:
    return np.maximum(0.0, np.asarray(bf, float) - 3.0) ** 1.5


def usable(reports: pd.DataFrame) -> pd.DataFrame:
    """Rows with the numbers needed for analysis, excluding rows with errors."""
    df = reports.copy()
    need = ["speed_kn", "me_fuel_t", "steaming_hours", "beaufort"]
    ok = df[need].notna().all(axis=1) & (df["steaming_hours"] > 0) & (df["me_fuel_t"] > 0)
    ok &= df["speed_kn"] > 0
    ok &= df["status"] != "error"
    df = df[ok].copy()
    df["fuel_24h"] = df["me_fuel_t"] * 24 / df["steaming_hours"]
    df["report_date"] = pd.to_datetime(df["report_date"])
    return df


def analyse(
    reports: pd.DataFrame, labels: dict[int, set[str]] | None = None, drydock_date: pd.Timestamp | None = None
) -> PerformanceResult:
    labels = labels or {}
    df = usable(reports).sort_values(["report_date", "report_id"])
    if len(df) < 20:
        raise ValueError("Not enough usable reports for analysis (need at least 20).")
    df["operational"] = [bool(labels.get(int(r), set()) & OPERATIONAL_LABELS) for r in df["report_id"]]
    t0 = drydock_date if drydock_date is not None else df["report_date"].min()
    df["day"] = (df["report_date"] - t0).dt.days.astype(float)
    df = df.reset_index(drop=True)

    calm_ok = (df["beaufort"] <= 4) & (df["status"] == "ok") & ~df["operational"]
    train = df[calm_ok & (df["day"] < TRAIN_WINDOW_DAYS)]
    train = _trim_outliers(train)
    ridge = Ridge(alpha=1e-6, fit_intercept=False).fit(cube_features(train), train["fuel_24h"])
    calm = ridge.predict(cube_features(df))

    hold = df[calm_ok & (df["day"] >= TRAIN_WINDOW_DAYS) & (df["day"] < HOLDOUT_WINDOW_DAYS)]
    mape = _mape(hold["fuel_24h"].to_numpy(float), calm[hold.index]) if len(hold) else float("nan")
    gb = GradientBoostingRegressor(n_estimators=150, max_depth=2, random_state=0)
    gb.fit(raw_features(train), train["fuel_24h"])
    mape_gb = _mape(hold["fuel_24h"].to_numpy(float), gb.predict(raw_features(hold))) if len(hold) else float("nan")

    ratio = df["fuel_24h"].to_numpy(float) / calm - 1
    shape = weather_shape(df["beaufort"])
    all_dates = [pd.Timestamp(d) for d in pd.to_datetime(reports["report_date"]).drop_duplicates()]
    fit_mask = (~df["operational"] & (df["status"] != "error")).to_numpy()

    # pass 1: global robust fit  ratio ~ day + shape  -> rough c, then find the cleaning step
    c = _fit_weather(df, ratio, shape, fit_mask, split_day=None)
    excess = _excess(df, calm, c)
    change = _detect_change(df.assign(excess_pct=excess)[fit_mask], all_dates)
    # pass 2: refit c with separate fouling lines before/after the step
    if change is not None:
        c = _fit_weather(df, ratio, shape, fit_mask, split_day=change["split_day"])
        excess = _excess(df, calm, c)

    df["expected_24h"] = _expected(df, calm, c)
    df["expected_fuel_t"] = df["expected_24h"] * df["steaming_hours"] / 24
    df["excess_pct"] = excess
    df["excess_pct_smoothed"] = df["excess_pct"].rolling(7, center=True, min_periods=3).median()
    dev = df["excess_pct"] - df["excess_pct_smoothed"]
    sigma = float(max(1.0, 1.4826 * np.nanmedian(np.abs(dev[fit_mask] - np.nanmedian(dev[fit_mask])))))

    events: list[dict[str, Any]] = []
    if change is not None:
        events.append(
            {"date": change["date"], "type": "detected_change", "source": "detected", "drop_pct": change["drop_pct"]}
        )

    # fouling trend per segment (Theil–Sen), excluding operational days and outliers
    trend_mask = fit_mask & (np.abs(dev.fillna(0)) < 3 * sigma).to_numpy()
    pts = df[trend_mask]
    bounds = [-1e9, change["split_day"], 1e9] if change else [-1e9, 1e9]
    df["fouling_trend_pct"] = np.nan
    segments: list[dict[str, Any]] = []
    for a, b in zip(bounds, bounds[1:], strict=False):
        seg = pts[(pts["day"] > a) & (pts["day"] <= b)]
        if len(seg) < 5:
            continue
        slope, intercept, lo, hi = theilslopes(seg["excess_pct"], seg["day"])
        sel = (df["day"] > a) & (df["day"] <= b)
        df.loc[sel, "fouling_trend_pct"] = intercept + slope * df.loc[sel, "day"]
        segments.append(
            {
                "start": str(seg["report_date"].min().date()),
                "end": str(seg["report_date"].max().date()),
                "slope_pct_per_month": round(float(slope) * 30, 2),
                "slope_ci_pct_per_month": [round(float(lo) * 30, 2), round(float(hi) * 30, 2)],
                "intercept_pct": round(float(intercept), 2),
                "n_days": len(seg),
            }
        )

    feats = df[["excess_pct", "speed_kn", "beaufort", "me_load_pct"]].copy()
    feats["me_load_pct"] = feats["me_load_pct"].fillna(feats["me_load_pct"].median())
    iso = IsolationForest(n_estimators=300, contamination=0.06, random_state=0).fit(feats)
    df["anomaly_score"] = -iso.score_samples(feats)
    df["is_anomaly"] = iso.predict(feats) == -1
    anomalies = df[df["is_anomaly"]].sort_values("anomaly_score", ascending=False).copy()
    anomalies["reason"] = [anomaly_reason(r, sigma) for r in anomalies.to_dict("records")]

    v007 = df[np.abs(dev) > 3 * sigma][
        ["report_id", "excess_pct", "excess_pct_smoothed", "fuel_24h", "expected_24h"]
    ].copy()

    model = {
        "type": "ridge_cube_law",
        "features": ["speed^3", "speed^3 x laden"],
        "coefficients": [round(float(x), 6) for x in ridge.coef_],
        "weather_coeff": round(c[0], 4),
        "laden_adjustment": round(c[1], 4),
        "train_window": [str(train["report_date"].min().date()), str(train["report_date"].max().date())],
        "train_days": len(train),
        "holdout_days": len(hold),
        "holdout_mape_pct": round(mape, 2),
        "gradient_boosting_mape_pct": round(mape_gb, 2),
        "residual_sigma_pct": round(sigma, 2),
    }
    trend = {
        "segments": segments,
        "main": max(segments, key=lambda s: s["n_days"]) if segments else None,
        "current": segments[-1] if segments else None,
    }
    return PerformanceResult(daily=df, model=model, trend=trend, events=events, anomalies=anomalies, v007=v007)


def _mape(y: np.ndarray, p: np.ndarray) -> float:
    return float(np.mean(np.abs(p - y) / y) * 100)


def _expected(df: pd.DataFrame, calm: np.ndarray, adj: tuple[float, float]) -> np.ndarray:
    c, d = adj
    laden = (df["leg_status"] == "laden").to_numpy(float)
    return np.asarray(calm * (1 + d * (laden - 0.5)) * (1 + c * weather_shape(df["beaufort"])))


def _excess(df: pd.DataFrame, calm: np.ndarray, adj: tuple[float, float]) -> np.ndarray:
    exp = _expected(df, calm, adj)
    return np.asarray((df["fuel_24h"].to_numpy(float) - exp) / exp * 100)


def _fit_weather(
    df: pd.DataFrame, ratio: np.ndarray, shape: np.ndarray, mask: np.ndarray, split_day: float | None
) -> tuple[float, float]:
    """Robust fit of  ratio ~ fouling line(s) + d * laden + c * shape.

    c is the weather coefficient; d corrects the laden/ballast calibration of the
    baseline (the first 30 days contain few days of one condition). Returns (c, d).
    """
    day = df["day"].to_numpy(float)
    laden = (df["leg_status"] == "laden").to_numpy(float) - 0.5
    if split_day is None:
        # without the cleaning step in the model, a condition term would absorb it
        X = np.column_stack([day, shape])
    else:
        after = (day > split_day).astype(float)
        X = np.column_stack([after, day * (1 - after), day * after, laden, shape])
    m = mask & np.isfinite(ratio)
    try:
        h = HuberRegressor(epsilon=1.5, alpha=1e-6, max_iter=1000).fit(X[m], ratio[m])
        c = float(h.coef_[-1])
        d = float(h.coef_[-2]) if split_day is not None else 0.0
    except ValueError:
        c, d = 0.02, 0.0
    return float(np.clip(c, 0.0, 0.1)), float(np.clip(d, -0.15, 0.15))


def _trim_outliers(train: pd.DataFrame) -> pd.DataFrame:
    """One robust pass: fit, drop residuals beyond 2.5 MAD-sigma."""
    if len(train) < 8:
        return train
    X, y = cube_features(train), train["fuel_24h"].to_numpy(float)
    p = Ridge(alpha=1e-6, fit_intercept=False).fit(X, y).predict(X)
    rel = (y - p) / p
    mad = 1.4826 * np.median(np.abs(rel - np.median(rel))) or 0.02
    return train[np.abs(rel - np.median(rel)) <= 2.5 * mad]


def _detect_change(pts: pd.DataFrame, all_dates: list[pd.Timestamp] | None = None) -> dict[str, Any] | None:
    """Best single downward step in a piecewise-linear fit. Candidate splits are
    port calls (gaps of >= MIN_PORT_GAP_DAYS between reports). The cleaning date is
    estimated as the second day of that port call."""
    pts = pts.sort_values("day")
    x, y = pts["day"].to_numpy(float), pts["excess_pct"].to_numpy(float)
    dates = pts["report_date"].to_numpy()
    n = len(x)
    if n < 16:
        return None

    def line(xs: np.ndarray, ys: np.ndarray) -> tuple[np.ndarray, float]:
        coef = np.polyfit(xs, ys, 1)
        r = ys - np.polyval(coef, xs)
        return coef, float(np.sum(np.minimum(r**2, (3 * 2.5) ** 2)))  # capped loss = robust

    _, base = line(x, y)
    best: tuple[float, int, float] | None = None
    for i in range(6, n - 5):
        if x[i] - x[i - 1] < MIN_PORT_GAP_DAYS:
            continue
        cl, sl = line(x[:i], y[:i])
        cr, sr = line(x[i:], y[i:])
        drop = float(np.polyval(cl, x[i - 1]) - np.polyval(cr, x[i]))
        if drop <= 0.5:
            continue
        if best is None or sl + sr < best[0]:
            best = (sl + sr, i, drop)
    if best is None or best[0] > 0.9 * base:
        return None
    _, i, drop = best
    lo, hi = pd.Timestamp(dates[i - 1]), pd.Timestamp(dates[i])
    # The gap may span excluded days (e.g. a whole slow-steaming voyage) and so
    # contain several port calls; the cleaning is at the last one before the step.
    inner = sorted(d for d in (all_dates if all_dates is not None else []) if lo <= d <= hi)
    port_start = lo
    for a, b in zip(inner, inner[1:], strict=False):
        if (b - a).days >= MIN_PORT_GAP_DAYS:
            port_start = a
    est = port_start + pd.Timedelta(days=2)
    return {"date": str(est.date()), "split_day": float(x[i - 1]), "drop_pct": round(drop, 2)}


def anomaly_reason(r: dict[str, Any], sigma: float) -> str:
    ex, bf = float(r["excess_pct"]), int(r["beaufort"])
    wx = "calm weather" if bf <= 4 else ("moderate weather" if bf <= 5 else "heavy weather")
    if ex > 2 * sigma:
        return f"Fuel {ex:.0f}% above expected in {wx} (BF {bf})."
    if ex < -2 * sigma:
        return f"Fuel {abs(ex):.0f}% below expected in {wx} (BF {bf})."
    if bf >= 7:
        return f"Heavy-weather day (BF {bf}) at {float(r['speed_kn']):.1f} kn; fuel within the expected range."
    return f"Unusual mix of speed {float(r['speed_kn']):.1f} kn, ME load {float(r['me_load_pct']):.0f}% and BF {bf}."
