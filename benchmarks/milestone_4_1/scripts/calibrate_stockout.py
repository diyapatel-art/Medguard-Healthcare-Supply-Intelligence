"""Calibrate stockout demand estimation & emergency alert thresholds on DEV and CALIBRATION splits ONLY."""

from datetime import timedelta
import json
import math
from pathlib import Path
import statistics
import sys

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from scenarios_m41 import M41ScenarioSpec, PREDICTION_DATE, build_all_splits, simulate_ground_truth


def build_padded_series(history: list[tuple[int, int]], today=PREDICTION_DATE, window_days: int = 30) -> tuple[list[int], float]:
    """Build chronological daily consumption vector padding missing zero-demand days cleanly."""
    if not history:
        return [], 0.0
    date_totals: dict[object, int] = {}
    for days_ago, qty in history:
        d = today - timedelta(days=days_ago)
        date_totals[d] = date_totals.get(d, 0) + qty
    min_d = min(date_totals.keys())
    max_d = max(date_totals.keys())
    cutoff = today - timedelta(days=window_days)
    start_d = max(min_d, cutoff)
    # If trailing gap exists (e.g. bursts logged ending 5 days ago), pad through yesterday (or today if logged today)
    end_d = today if max_d == today else max(max_d, today - timedelta(days=1))
    if (end_d - start_d).days + 1 > window_days:
        start_d = end_d - timedelta(days=window_days - 1)
    series = []
    cur = start_d
    while cur <= end_d:
        series.append(date_totals.get(cur, 0))
        cur += timedelta(days=1)
    zero_frac = sum(1 for v in series if v == 0) / max(1, len(series))
    return series, zero_frac


def simulate_runway(starting_stock: int, daily_demand: float, arrivals: dict[int, int], horizon: int = 60) -> float | None:
    if daily_demand <= 0:
        return None
    stock = float(starting_stock)
    for d in range(horizon):
        stock += float(arrivals.get(d, 0))
        if stock <= 0:
            return float(d)
        if stock < daily_demand:
            return round(d + stock / daily_demand, 1)
        stock -= daily_demand
    return round(horizon + stock / daily_demand, 1)


def score_candidate(
    scenarios: list[M41ScenarioSpec],
    *,
    shift_blend: float,
    lead_buffer_days: float,
    rel_threshold: float,
    min_reliable_days: int,
) -> dict:
    errs = []
    tp = fp = fn = tn = 0
    for spec in scenarios:
        series, zero_frac = build_padded_series(spec.history_series_past_30d)
        days_obs = len(series)
        mean_val = sum(series) / days_obs if days_obs else 0.0
        std_val = statistics.stdev(series) if days_obs >= 2 else 0.0
        cv_val = (std_val / mean_val) if mean_val > 0 else 0.0

        # Shift-adaptive demand estimate for non-intermittent surges
        eff_demand = mean_val
        if days_obs >= 10 and zero_frac < 0.45 and mean_val > 0:
            recent_7 = sum(series[-7:]) / min(7, len(series))
            if recent_7 >= mean_val * 1.25 and (recent_7 - mean_val) >= 0.4 * std_val:
                eff_demand = (1.0 - shift_blend) * mean_val + shift_blend * recent_7

        arrivals = {}
        min_rel = 1.0
        for exp_off, q, kind in spec.scheduled_incoming_known_at_t0:
            arrivals[exp_off] = arrivals.get(exp_off, 0) + q
            if kind == "PO":
                min_rel = min(min_rel, spec.supplier_reliability_score)

        # Effective arrival simulation: if PO reliability is below threshold, compute conservative arrival fallback too
        pred_days = simulate_runway(spec.initial_confirmed_stock, eff_demand, arrivals)
        pred_days_no_inc = simulate_runway(spec.initial_confirmed_stock, eff_demand, {})

        stat_safety = math.ceil(1.65 * std_val * math.sqrt(spec.configured_lead_time_days))
        eff_safety = max(spec.safety_stock_level, stat_safety)

        if spec.initial_confirmed_stock == 0 and (eff_demand > 0 or days_obs == 0):
            risk = "CRITICAL"
        elif days_obs < min_reliable_days or eff_demand <= 0:
            risk = "INSUFFICIENT_DATA"
        else:
            assert pred_days is not None
            uncert_extra = 1.0 if cv_val >= 0.35 else 0.0
            po_delay_fragile = bool(arrivals) and min_rel < rel_threshold and pred_days_no_inc is not None and pred_days_no_inc <= (spec.configured_lead_time_days + lead_buffer_days)
            if pred_days <= 3.0 or (spec.safety_stock_level > 0 and spec.initial_confirmed_stock < spec.safety_stock_level * 0.5 and not arrivals):
                risk = "CRITICAL"
            elif pred_days <= (spec.configured_lead_time_days + lead_buffer_days + uncert_extra) or spec.initial_confirmed_stock <= eff_safety or po_delay_fragile:
                risk = "HIGH"
            elif pred_days <= (spec.configured_lead_time_days * 2.0 + lead_buffer_days):
                risk = "MODERATE"
            else:
                risk = "LOW"

        actual_days, _, actual_urgent = simulate_ground_truth(spec)
        if pred_days is not None and actual_days is not None and risk != "INSUFFICIENT_DATA":
            errs.append(abs(pred_days - actual_days))

        pred_alert = risk in ("CRITICAL", "HIGH")
        if pred_alert and actual_urgent:
            tp += 1
        elif pred_alert and not actual_urgent:
            fp += 1
        elif not pred_alert and actual_urgent:
            fn += 1
        else:
            tn += 1

    mae = round(sum(errs) / len(errs), 2) if errs else 0.0
    rmse = round(math.sqrt(sum(e * e for e in errs) / len(errs)), 2) if errs else 0.0
    prec = round(tp / (tp + fp), 3) if (tp + fp) else 0.0
    rec = round(tp / (tp + fn), 3) if (tp + fn) else 0.0
    f1 = round(2 * prec * rec / (prec + rec), 3) if (prec + rec) else 0.0
    return {"mae": mae, "rmse": rmse, "tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": prec, "recall": rec, "f1": f1}


if __name__ == "__main__":
    splits = build_all_splits()
    cal = splits["CALIBRATION"]
    for shift_blend in (0.0, 0.5, 0.7):
        for buf in (1.5, 2.0, 2.5):
            for rel_th in (0.85, 0.90):
                res = score_candidate(cal, shift_blend=shift_blend, lead_buffer_days=buf, rel_threshold=rel_th, min_reliable_days=3)
                print(f"blend={shift_blend} buf={buf} rel={rel_th} -> {res}")
