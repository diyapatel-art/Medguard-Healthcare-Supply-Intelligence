"""Milestone 4.4 Independent Paired Validation Suite (Old M4.3 Baseline vs Corrected M4.4).

Uses strictly independent multi-seed scenarios (M44_CAL seed 4401, M44_HELDOUT seed 4402):
- High-reliability delayed suppliers
- Low-reliability on-time deliveries (IN_TRANSIT & buffered)
- Supplier cancellations & explicit CANCELLED status
- Partial fulfillment & RECEIPT transaction conflict
- Delayed / Overdue POs
- Multiple staggered incoming orders
- Reporting outages & delayed syncs
- Abrupt demand reduction, gradual reduction, temporary dip + recovery, post-drop rebound
- Combined demand surge + supply delay disruptions
"""

import csv
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import json
import math
from pathlib import Path
import random
import statistics
import sys
from xml.sax.saxutils import escape

ROOT_DIR = Path(__file__).resolve().parents[3]
BACKEND_DIR = ROOT_DIR / "backend"
M41_SCRIPTS = ROOT_DIR / "benchmarks" / "milestone_4_1" / "scripts"
M44_DIR = Path(__file__).resolve().parents[1]

for p in (BACKEND_DIR, M41_SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.core.database import build_engine  # noqa: E402
from app.models import Base  # noqa: E402
from app.models.facility import HealthcareFacility, Supplier  # noqa: E402
from app.models.inventory import ConsumptionHistory, InventoryRecord, InventoryTransaction  # noqa: E402
from app.models.medicine import Medicine, MedicineBatch  # noqa: E402
from app.models.operations import ProcurementOrder, TransferRequest  # noqa: E402
from app.services.stockout_service import _simulate_days_until_stockout, predict_facility_medicine_stockout  # noqa: E402
from scenarios_m41 import HORIZON_DAYS, PREDICTION_DATE, PREDICTION_DT  # noqa: E402


@dataclass(frozen=True)
class M44Scenario:
    split: str
    seed: int
    scenario_id: str
    category: str
    description: str
    confirmed_stock: int
    safety_stock: int
    configured_lead_time: int
    supplier_reliability: float
    verification_age_days: int
    history_past_30d: list[tuple[int, int]]
    future_daily_demand_60d: list[int]
    # List of (code, status, exp_day_offset, qty_ordered, receipt_tx_qty)
    pos_known_at_t0: list[tuple[str, str, int, int, int]]
    transfers_known_at_t0: list[tuple[str, str, int, int]]  # (code, status, day_off, qty)
    actual_future_arrivals: list[tuple[int, int]]  # Ground-truth physical arrivals post-t0


def _sim_gt(stock: int, fut_demand: list[int], arrivals: list[tuple[int, int]], lead_time: int) -> tuple[float | None, bool, float | None]:
    """Return (actual_runway_with_arrivals, actual_urgent, actual_shelf_only_runway)."""
    arr_map: dict[int, int] = {}
    for d, q in arrivals:
        arr_map[d] = arr_map.get(d, 0) + q

    def _run(use_arr: bool) -> float | None:
        s = float(stock)
        for day in range(HORIZON_DAYS):
            if use_arr:
                s += float(arr_map.get(day, 0))
            dem = float(fut_demand[day])
            if dem <= 0:
                continue
            if s <= 0:
                return float(day)
            if s < dem:
                return round(day + (s / dem), 1)
            s -= dem
        mean_tail = sum(fut_demand[-7:]) / 7.0
        return round(HORIZON_DAYS + (s / mean_tail), 1) if mean_tail > 0 else None

    act_proj = _run(True)
    act_shelf = _run(False)
    urgent = act_proj is not None and act_proj <= float(lead_time + 3)
    return act_proj, urgent, act_shelf


def _old_m43_stockout_reference(sc: M44Scenario) -> dict:
    """Exact pre-M4.4 Milestone 4.2/4.3 rules (no downward shift, treats overdue PO as day-0, trusts >=0.88 ORDERED POs)."""
    # Consumption rate (M4.2 reporting guard + upward-only shift)
    totals = {d: q for d, q in sc.history_past_30d}
    min_d, max_d = min(totals), max(totals)
    has_zeros = any(q == 0 for q in totals.values())
    sorted_d = sorted(totals.keys())
    max_int = max(((sorted_d[i + 1] - sorted_d[i]) - 1 for i in range(len(sorted_d) - 1)), default=0)
    has_gap = (min_d >= 7 and not has_zeros) or (max_int >= 7 and not has_zeros) or (sc.verification_age_days >= 5 and (30 - len(totals)) >= 3 and not has_zeros)
    if has_gap:
        series = [totals[d] for d in sorted(totals.keys(), reverse=True)]
    else:
        series = [totals.get(d, 0) for d in range(30, 0, -1)]
    n = len(series)
    mean_v = sum(series) / n
    std_v = statistics.stdev(series) if n >= 2 else 0.0
    cv_v = (std_v / mean_v) if mean_v > 0 else 0.0
    zf = sum(1 for v in series if v == 0) / n
    r7 = sum(series[-7:]) / len(series[-7:])
    rate = mean_v
    if n >= 10 and zf < 0.45 and mean_v > 0 and r7 >= mean_v * 1.25 and (r7 - mean_v) >= 0.4 * std_v:
        rate = 0.30 * mean_v + 0.70 * r7
    rate = round(rate, 2)

    # Old PO handling: only ORDERED/IN_TRANSIT, no receipt check, overdue clamped max(0, off)
    arr: dict[int, int] = {}
    inc_total = 0
    for _code, status, off, qty, _rec in sc.pos_known_at_t0:
        if status in ("ORDERED", "IN_TRANSIT"):
            doff = max(0, off)
            arr[doff] = arr.get(doff, 0) + qty
            inc_total += qty
    for _code, status, off, qty in sc.transfers_known_at_t0:
        if status in ("APPROVED", "DISPATCHED", "PICKED_UP", "IN_TRANSIT"):
            arr[off] = arr.get(off, 0) + qty
            inc_total += qty

    d_proj = _simulate_days_until_stockout(starting_stock=sc.confirmed_stock, daily_demand=rate, arrivals_by_day=arr)
    d_conf = _simulate_days_until_stockout(starting_stock=sc.confirmed_stock, daily_demand=rate, arrivals_by_day={})
    eff_safety = max(sc.safety_stock, int(math.ceil(1.65 * std_v * math.sqrt(sc.configured_lead_time))))
    rop = int(math.ceil(rate * sc.configured_lead_time + eff_safety))
    inc_within = sum(q for o, q in arr.items() if o <= sc.configured_lead_time)
    po_fragile = inc_total > 0 and sc.supplier_reliability < 0.88 and d_conf is not None and d_conf <= (sc.configured_lead_time + 2.0)

    if sc.confirmed_stock == 0:
        risk = "CRITICAL"
    elif d_proj is None:
        risk = "INSUFFICIENT_DATA"
    elif d_proj <= 3.0 or (sc.safety_stock > 0 and sc.confirmed_stock < sc.safety_stock * 0.5 and inc_within == 0):
        risk = "CRITICAL"
    elif d_proj <= (sc.configured_lead_time + 2.0 + (1.0 if cv_v >= 0.35 else 0.0)) or sc.confirmed_stock <= eff_safety or po_fragile:
        risk = "HIGH"
    elif d_proj <= (sc.configured_lead_time * 2 + 2.0) or sc.confirmed_stock <= rop:
        risk = "MODERATE"
    else:
        risk = "LOW"
    return {"avg_daily": rate, "proj_days": d_proj, "conf_days": d_conf, "risk": risk}


def _clf(act_urg: bool, risk: str) -> str:
    alert = risk in ("CRITICAL", "HIGH")
    if act_urg and alert:
        return "TP"
    if not act_urg and alert:
        return "FP"
    if act_urg and not alert:
        return "FN"
    return "TN"


def _agg(rows: list[dict], *, prefix: str) -> dict:
    p_errs = [r[f"{prefix}_proj_err"] for r in rows if r[f"{prefix}_proj_err"] is not None]
    c_errs = [r[f"{prefix}_conf_err"] for r in rows if r[f"{prefix}_conf_err"] is not None]
    tp = sum(1 for r in rows if r[f"{prefix}_outcome"] == "TP")
    fp = sum(1 for r in rows if r[f"{prefix}_outcome"] == "FP")
    fn = sum(1 for r in rows if r[f"{prefix}_outcome"] == "FN")
    tn = sum(1 for r in rows if r[f"{prefix}_outcome"] == "TN")
    prec = round(tp / (tp + fp), 3) if (tp + fp) else 0.0
    rec = round(tp / (tp + fn), 3) if (tp + fn) else 0.0
    f1 = round(2 * prec * rec / (prec + rec), 3) if (prec + rec) else 0.0
    return {
        "n": len(rows),
        "mae_projected": round(sum(p_errs) / len(p_errs), 2) if p_errs else 0.0,
        "rmse_projected": round(math.sqrt(sum(e * e for e in p_errs) / len(p_errs)), 2) if p_errs else 0.0,
        "mae_confirmed": round(sum(c_errs) / len(c_errs), 2) if c_errs else 0.0,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": prec,
        "recall": rec,
        "f1": f1,
    }


def build_m44_scenarios() -> list[M44Scenario]:
    out: list[M44Scenario] = []
    splits = [("M44_CALIBRATION", 4401, 4), ("M44_HELDOUT", 4402, 8)]

    for split_name, seed, reps in splits:
        rng = random.Random(seed)
        c_idx = 0

        def _nid(cat: str) -> str:
            nonlocal c_idx
            c_idx += 1
            return f"{split_name[:7]}_{c_idx:03d}_{cat[:8]}"

        for k in range(reps):
            rate = rng.randint(15, 22)
            hist_flat = [(d, rate) for d in range(1, 31)]

            # 1. High-reliability delayed supplier (ORDERED slips +5d)
            out.append(
                M44Scenario(
                    split=split_name,
                    seed=seed,
                    scenario_id=_nid("1_hi_rel_dly"),
                    category="1_high_rel_delayed_po",
                    description="Reliability 0.96 ORDERED PO day 2 slips to day 7.",
                    confirmed_stock=rate * 4,
                    safety_stock=rate * 2,
                    configured_lead_time=4,
                    supplier_reliability=0.96,
                    verification_age_days=1,
                    history_past_30d=hist_flat,
                    future_daily_demand_60d=[rate] * HORIZON_DAYS,
                    pos_known_at_t0=[(f"PO-H-{k}", "ORDERED", 2, rate * 10, 0)],
                    transfers_known_at_t0=[],
                    actual_future_arrivals=[(7, rate * 10)],
                )
            )

            # 2. Low-reliability supplier delivering ON TIME:
            # sub 0: IN_TRANSIT covered (4d shelf + shipped PO), sub 1: ORDERED buffered (8d shelf),
            # sub 2: ORDERED low-shelf (4d) that actually arrives day 2 (honest unshipped-contingency FP!)
            sub_lo = k % 3
            po_stat_lo = "IN_TRANSIT" if sub_lo == 0 else "ORDERED"
            conf_days_lo = 8 if sub_lo == 1 else 4
            out.append(
                M44Scenario(
                    split=split_name,
                    seed=seed,
                    scenario_id=_nid("2_lo_rel_ontime"),
                    category="2_low_rel_ontime_po",
                    description=f"Reliability 0.65 {po_stat_lo} ({conf_days_lo}d shelf) delivers on time day 2.",
                    confirmed_stock=rate * conf_days_lo,
                    safety_stock=rate * 2,
                    configured_lead_time=4,
                    supplier_reliability=0.65,
                    verification_age_days=1,
                    history_past_30d=hist_flat,
                    future_daily_demand_60d=[rate] * HORIZON_DAYS,
                    pos_known_at_t0=[(f"PO-L-{k}", po_stat_lo, 2, rate * 10, 0)],
                    transfers_known_at_t0=[],
                    actual_future_arrivals=[(2, rate * 10)],
                )
            )

            # 3. PO cancellation (half ORDERED cancelled post-t0; half explicit CANCELLED status)
            explicit_cancel = (k % 2 == 1)
            out.append(
                M44Scenario(
                    split=split_name,
                    seed=seed,
                    scenario_id=_nid("3_cancel"),
                    category="3_po_cancellation",
                    description="Explicit CANCELLED PO vs unannounced post-t0 ORDERED cancellation.",
                    confirmed_stock=rate * (8 if explicit_cancel else 4),
                    safety_stock=rate * 2,
                    configured_lead_time=4,
                    supplier_reliability=0.95,
                    verification_age_days=1,
                    history_past_30d=hist_flat,
                    future_daily_demand_60d=[rate] * HORIZON_DAYS,
                    pos_known_at_t0=[(f"PO-C-{k}", "CANCELLED" if explicit_cancel else "ORDERED", 2, rate * 12, 0)],
                    transfers_known_at_t0=[],
                    actual_future_arrivals=[],
                )
            )

            # 4. Partial fulfillment & RECEIPT conflict
            has_conflict = (k % 2 == 1)
            out.append(
                M44Scenario(
                    split=split_name,
                    seed=seed,
                    scenario_id=_nid("4_partial"),
                    category="4_partial_and_conflict",
                    description="PARTIALLY_FULFILLED or ORDERED PO with matching RECEIPT tx conflict.",
                    confirmed_stock=rate * (4 if has_conflict else 3),
                    safety_stock=rate * 2,
                    configured_lead_time=4,
                    supplier_reliability=0.91,
                    verification_age_days=1,
                    history_past_30d=hist_flat,
                    future_daily_demand_60d=[rate] * HORIZON_DAYS,
                    pos_known_at_t0=[
                        (f"PO-P-{k}", "ORDERED" if has_conflict else "PARTIALLY_FULFILLED", 2, rate * 12, rate * 12 if has_conflict else rate * 9)
                    ],
                    transfers_known_at_t0=[],
                    actual_future_arrivals=[] if has_conflict else [(2, rate * 3)],
                )
            )

            # 5. Overdue / stale delivery expected 3d ago with no receipt
            out.append(
                M44Scenario(
                    split=split_name,
                    seed=seed,
                    scenario_id=_nid("5_overdue"),
                    category="5_overdue_stale_po",
                    description="ORDERED PO expected 3 days ago with no receipt yet.",
                    confirmed_stock=rate * 5,
                    safety_stock=rate * 2,
                    configured_lead_time=4,
                    supplier_reliability=0.92,
                    verification_age_days=1,
                    history_past_30d=hist_flat,
                    future_daily_demand_60d=[rate] * HORIZON_DAYS,
                    pos_known_at_t0=[(f"PO-O-{k}", "ORDERED", -3, rate * 10, 0)],
                    transfers_known_at_t0=[],
                    actual_future_arrivals=[],
                )
            )

            # 6. Multiple staggered incoming orders (day 0 verified TRANSFER + day 3 ORDERED PO)
            need_urgent = (k % 2 == 1)
            out.append(
                M44Scenario(
                    split=split_name,
                    seed=seed,
                    scenario_id=_nid("6_multi_inc"),
                    category="6_multiple_incoming",
                    description="Verified day-0 transfer bridge + day-3 PO vs delayed unbridged multi-PO.",
                    confirmed_stock=rate * (2 if need_urgent else 3),
                    safety_stock=rate * 2,
                    configured_lead_time=4,
                    supplier_reliability=0.94,
                    verification_age_days=1,
                    history_past_30d=hist_flat,
                    future_daily_demand_60d=[rate] * HORIZON_DAYS,
                    pos_known_at_t0=[(f"PO-M-{k}", "ORDERED", 3, rate * 10, 0)],
                    transfers_known_at_t0=[] if need_urgent else [(f"TR-M-{k}", "IN_TRANSIT", 0, rate * 5)],
                    actual_future_arrivals=[(8, rate * 10)] if need_urgent else [(0, rate * 5), (3, rate * 10)],
                )
            )

            # 7. Reporting outage (11-day telemetry blackout)
            out.append(
                M44Scenario(
                    split=split_name,
                    seed=seed,
                    scenario_id=_nid("7_outage"),
                    category="7_reporting_outage",
                    description="11-day reporting blackout with confirmed stock covering 5d.",
                    confirmed_stock=rate * 5,
                    safety_stock=rate * 2,
                    configured_lead_time=4,
                    supplier_reliability=0.95,
                    verification_age_days=11,
                    history_past_30d=[(d, rate) for d in range(12, 31)],
                    future_daily_demand_60d=[rate] * HORIZON_DAYS,
                    pos_known_at_t0=[],
                    transfers_known_at_t0=[],
                    actual_future_arrivals=[],
                )
            )

            # 8. Demand reduction variants (abrupt sustained, gradual, temporary dip+recovery, post-drop rebound)
            sub_mode = k % 4
            if sub_mode == 0:  # Abrupt sustained drop 32 -> 6/d (non-urgent 15d)
                h_dr = [(d, 6 if d <= 7 else 32) for d in range(1, 31)]
                f_dr = [6] * HORIZON_DAYS
                st_dr = 90
            elif sub_mode == 1:  # Gradual sustained drop 30 -> 8/d (non-urgent 14d)
                h_dr = [(d, max(8, int(round(8 + (d / 30.0) * 22)))) for d in range(1, 31)]
                f_dr = [8] * HORIZON_DAYS
                st_dr = 112
            elif sub_mode == 2:  # Temporary 3d dip 28 -> 6(d4..6) -> 28(d1..3) [true urgent 5.0d!]
                h_dr = [(d, 6 if d in (3, 4, 5) else 28) for d in range(1, 31)]
                f_dr = [28] * HORIZON_DAYS
                st_dr = 140
            else:  # Rebound upward after reduction 24 -> 6(d4..10) -> 30(d1..3) [true urgent 4.5d!]
                h_dr = [(d, 30 if d <= 3 else (6 if d <= 10 else 24)) for d in range(1, 31)]
                f_dr = [30] * HORIZON_DAYS
                st_dr = 135
            out.append(
                M44Scenario(
                    split=split_name,
                    seed=seed,
                    scenario_id=_nid("8_dem_red"),
                    category="8_demand_reduction_and_recovery",
                    description=f"Demand reduction mode {sub_mode}: {'abrupt_drop' if sub_mode==0 else ('gradual_drop' if sub_mode==1 else ('temp_dip_recovery' if sub_mode==2 else 'post_drop_rebound'))}.",
                    confirmed_stock=st_dr,
                    safety_stock=20,
                    configured_lead_time=4,
                    supplier_reliability=0.95,
                    verification_age_days=1,
                    history_past_30d=h_dr,
                    future_daily_demand_60d=f_dr,
                    pos_known_at_t0=[],
                    transfers_known_at_t0=[],
                    actual_future_arrivals=[],
                )
            )

            # 9. Combined demand surge + delayed PO
            spike_r = int(round(rate * 1.7))
            out.append(
                M44Scenario(
                    split=split_name,
                    seed=seed,
                    scenario_id=_nid("9_comb"),
                    category="9_combined_disruption",
                    description="Recent 5d demand surge + reliable vendor PO slipping +5d.",
                    confirmed_stock=spike_r * 4,
                    safety_stock=rate * 2,
                    configured_lead_time=4,
                    supplier_reliability=0.95,
                    verification_age_days=1,
                    history_past_30d=[(d, spike_r if d <= 5 else rate) for d in range(1, 31)],
                    future_daily_demand_60d=[spike_r] * HORIZON_DAYS,
                    pos_known_at_t0=[(f"PO-X-{k}", "ORDERED", 3, spike_r * 10, 0)],
                    transfers_known_at_t0=[],
                    actual_future_arrivals=[(8, spike_r * 10)],
                )
            )
    return out


def _generate_charts(out_dir: Path, cat_rows: list[dict]) -> list[str]:
    charts_dir = out_dir / "charts"
    charts_dir.mkdir(parents=True, exist_ok=True)
    w, h = 800, 500
    left, top = 260, 74
    bar_w = 460
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<rect width="100%" height="100%" fill="#FBF9F4" rx="10" />',
        '<text x="24" y="34" font-family="Segoe UI, Arial, sans-serif" font-size="16" font-weight="700" fill="#343B35">Old (M4.3) vs Corrected (M4.4) F1 Score Across Held-Out Disruption Categories</text>',
        '<text x="24" y="54" font-family="Segoe UI, Arial, sans-serif" font-size="11.5" fill="#778078">Paired synthetic evaluation (M44_HELDOUT, N=72): Beige/Terracotta = Old M4.3, Sage/Teal = Corrected M4.4</text>',
    ]
    for i, r in enumerate(cat_rows):
        y = top + i * 44
        old_f1 = float(r["old_f1"])
        new_f1 = float(r["new_f1"])
        lines.append(
            f'<text x="{left - 12}" y="{y + 18}" text-anchor="end" font-family="Segoe UI, Arial, sans-serif" font-size="11.5" font-weight="600" fill="#343B35">{escape(r["category"])}</text>'
        )
        lines.append(f'<rect x="{left}" y="{y + 2}" width="{max(2.0, old_f1 * bar_w):.1f}" height="13" rx="3" fill="#C26D53" />')
        lines.append(f'<rect x="{left}" y="{y + 18}" width="{max(2.0, new_f1 * bar_w):.1f}" height="13" rx="3" fill="#4E6E58" />')
        lines.append(
            f'<text x="{left + max(old_f1, new_f1) * bar_w + 10:.1f}" y="{y + 20}" font-family="Segoe UI, Arial, sans-serif" font-size="11" font-weight="600" fill="#343B35">{old_f1:.3f} -> {new_f1:.3f} (FN {r["old_fn"]}->{r["new_fn"]}, FP {r["old_fp"]}->{r["new_fp"]})</text>'
        )
    lines.append("</svg>")
    p = charts_dir / "old_vs_corrected_f1_by_category.svg"
    p.write_text("\n".join(lines), encoding="utf-8")

    # Second chart: Confirmed vs Projected MAE by Held-out Category
    w2, h2 = 800, 500
    lines2 = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w2}" height="{h2}" viewBox="0 0 {w2} {h2}">',
        '<rect width="100%" height="100%" fill="#FBF9F4" rx="10" />',
        '<text x="24" y="34" font-family="Segoe UI, Arial, sans-serif" font-size="16" font-weight="700" fill="#343B35">Corrected (M4.4) Confirmed-Stock MAE vs Projected-Runway MAE</text>',
        '<text x="24" y="54" font-family="Segoe UI, Arial, sans-serif" font-size="11.5" fill="#778078">M44_HELDOUT (N=72): Sage = Confirmed Shelf MAE (vs actual no-PO); Teal = Projected MAE (vs realized outcome)</text>',
    ]
    max_mae = max([1.0] + [max(float(r["new_mae_conf"]), float(r["new_mae_proj"])) for r in cat_rows])
    for i, r in enumerate(cat_rows):
        y = top + i * 44
        mc = float(r["new_mae_conf"])
        mp = float(r["new_mae_proj"])
        lines2.append(
            f'<text x="{left - 12}" y="{y + 18}" text-anchor="end" font-family="Segoe UI, Arial, sans-serif" font-size="11.5" font-weight="600" fill="#343B35">{escape(r["category"])}</text>'
        )
        lines2.append(f'<rect x="{left}" y="{y + 2}" width="{max(2.0, (mc / max_mae) * bar_w):.1f}" height="13" rx="3" fill="#4E6E58" />')
        lines2.append(f'<rect x="{left}" y="{y + 18}" width="{max(2.0, (mp / max_mae) * bar_w):.1f}" height="13" rx="3" fill="#76A6A0" />')
        lines2.append(
            f'<text x="{left + (max(mc, mp) / max_mae) * bar_w + 10:.1f}" y="{y + 20}" font-family="Segoe UI, Arial, sans-serif" font-size="11" font-weight="600" fill="#343B35">Conf {mc:.2f}d | Proj {mp:.2f}d</text>'
        )
    lines2.append("</svg>")
    p2 = charts_dir / "confirmed_vs_projected_error.svg"
    p2.write_text("\n".join(lines2), encoding="utf-8")
    return [p.name, p2.name]


def main() -> None:
    M44_DIR.mkdir(parents=True, exist_ok=True)
    scenarios = build_m44_scenarios()

    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, class_=Session)

    detail_rows: list[dict] = []
    for idx, sc in enumerate(scenarios, start=1):
        old_res = _old_m43_stockout_reference(sc)
        act_proj, act_urg, act_conf = _sim_gt(
            sc.confirmed_stock, sc.future_daily_demand_60d, sc.actual_future_arrivals, sc.configured_lead_time
        )

        with SessionLocal() as db:
            sup = Supplier(
                supplier_code=f"SUP-44-{idx}",
                name=f"M44 Supplier {idx} [SYNTHETIC]",
                average_lead_time_days=sc.configured_lead_time,
                reliability_score=sc.supplier_reliability,
                supports_cold_chain=True,
                is_active=True,
            )
            fac = HealthcareFacility(
                facility_code=f"FAC-44-{idx:03d}",
                name=f"M44 Clinic {idx} [SYNTHETIC]",
                facility_type="PHC",
                district="Validation",
                region_zone="Z1",
                address_summary="Synthetic",
                latitude=12.95,
                longitude=77.59,
                cold_chain_capable=True,
                storage_capacity_units=5000,
                is_synthetic_demo=True,
                is_active=True,
            )
            hub = HealthcareFacility(
                facility_code=f"HUB-44-{idx:03d}",
                name=f"M44 Hub {idx} [SYNTHETIC]",
                facility_type="WAREHOUSE",
                district="Validation",
                region_zone="Z1",
                address_summary="Synthetic",
                latitude=12.97,
                longitude=77.60,
                cold_chain_capable=True,
                storage_capacity_units=10000,
                is_synthetic_demo=True,
                is_active=True,
            )
            med = Medicine(
                medicine_code=f"MED-44-{idx:03d}",
                name=f"M44 Med {idx}",
                generic_name="Generic",
                category="Essential",
                dosage_form="Tablet",
                unit="units",
                storage_requirement="AMBIENT",
                unit_cost_inr=10.0,
                is_essential=True,
                min_shelf_life_days_for_transfer=30,
            )
            db.add_all([sup, fac, hub, med])
            db.flush()

            b = MedicineBatch(
                medicine_id=med.id,
                supplier_id=sup.id,
                batch_number=f"B-44-{idx}",
                manufacturing_date=PREDICTION_DATE - timedelta(days=90),
                expiry_date=PREDICTION_DATE + timedelta(days=240),
                is_valid=True,
            )
            db.add(b)
            db.flush()
            inv = InventoryRecord(
                facility_id=fac.id,
                medicine_id=med.id,
                batch_id=b.id,
                quantity_on_hand=sc.confirmed_stock,
                safety_stock_level=sc.safety_stock,
                last_verified_at=PREDICTION_DT - timedelta(days=sc.verification_age_days),
                verification_status="VERIFIED",
                is_transferable_confirmed=True,
            )
            db.add(inv)
            db.flush()

            for d_off, q in sc.history_past_30d:
                db.add(
                    ConsumptionHistory(
                        facility_id=fac.id,
                        medicine_id=med.id,
                        usage_date=PREDICTION_DATE - timedelta(days=d_off),
                        quantity_consumed=q,
                    )
                )
            for p_code, p_stat, p_off, p_qty, p_rec in sc.pos_known_at_t0:
                db.add(
                    ProcurementOrder(
                        order_code=p_code,
                        facility_id=fac.id,
                        medicine_id=med.id,
                        supplier_id=sup.id,
                        quantity_ordered=p_qty,
                        estimated_cost_inr=p_qty * 10.0,
                        expected_delivery_at=PREDICTION_DT + timedelta(days=p_off),
                        status=p_stat,
                    )
                )
                if p_rec > 0:
                    db.add(
                        InventoryTransaction(
                            transaction_ref=f"TX-REC-{p_code}",
                            inventory_record_id=inv.id,
                            facility_id=fac.id,
                            medicine_id=med.id,
                            batch_id=b.id,
                            transaction_type="RECEIPT",
                            quantity_delta=p_rec,
                            previous_quantity=0,
                            new_quantity=sc.confirmed_stock,
                            has_supporting_document=True,
                            reference_note=f"Receipt for {p_code}",
                        )
                    )
            for t_code, t_stat, t_off, t_qty in sc.transfers_known_at_t0:
                db.add(
                    TransferRequest(
                        request_code=t_code,
                        source_facility_id=hub.id,
                        destination_facility_id=fac.id,
                        medicine_id=med.id,
                        batch_id=b.id,
                        quantity_requested=t_qty,
                        urgency="HIGH",
                        status=t_stat,
                        estimated_travel_minutes=60 if t_off == 0 else 600,
                    )
                )
            db.flush()
            new_res = predict_facility_medicine_stockout(db, facility=fac, medicine=med, reference_now=PREDICTION_DT)
            no_cred_res = predict_facility_medicine_stockout(
                db, facility=fac, medicine=med, reference_now=PREDICTION_DT, exclude_incoming=True
            )
            db.rollback()

        detail_rows.append(
            {
                "split": sc.split,
                "seed": sc.seed,
                "scenario_id": sc.scenario_id,
                "category": sc.category,
                "description": sc.description,
                "actual_projected_days": act_proj,
                "actual_confirmed_days": act_conf,
                "actual_urgent": act_urg,
                "old_risk": old_res["risk"],
                "old_proj_days": old_res["proj_days"],
                "old_conf_days": old_res["conf_days"],
                "old_proj_err": round(abs(old_res["proj_days"] - act_proj), 2) if (old_res["proj_days"] is not None and act_proj is not None) else None,
                "old_conf_err": round(abs(old_res["conf_days"] - act_conf), 2) if (old_res["conf_days"] is not None and act_conf is not None) else None,
                "old_outcome": _clf(act_urg, old_res["risk"]),
                "new_risk": new_res["risk_category"],
                "new_supply_status": new_res["incoming_supply_status"],
                "new_uncertainty": new_res["uncertainty_level"],
                "new_proj_days": new_res["projected_runway_days"],
                "new_conf_days": new_res["confirmed_stock_runway_days"],
                "new_proj_err": round(abs(new_res["projected_runway_days"] - act_proj), 2) if (new_res["projected_runway_days"] is not None and act_proj is not None) else None,
                "new_conf_err": round(abs(new_res["confirmed_stock_runway_days"] - act_conf), 2) if (new_res["confirmed_stock_runway_days"] is not None and act_conf is not None) else None,
                "new_outcome": _clf(act_urg, new_res["risk_category"]),
                "nocred_risk": no_cred_res["risk_category"],
                "nocred_proj_err": round(abs(no_cred_res["projected_runway_days"] - act_proj), 2) if (no_cred_res["projected_runway_days"] is not None and act_proj is not None) else None,
                "nocred_conf_err": round(abs(no_cred_res["confirmed_stock_runway_days"] - act_conf), 2) if (no_cred_res["confirmed_stock_runway_days"] is not None and act_conf is not None) else None,
                "nocred_outcome": _clf(act_urg, no_cred_res["risk_category"]),
            }
        )

    with (M44_DIR / "m44_scenario_results.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(detail_rows[0].keys()))
        w.writeheader()
        w.writerows(detail_rows)

    summary_rows: list[dict] = []
    for sp_name in ("M44_CALIBRATION", "M44_HELDOUT"):
        sub = [r for r in detail_rows if r["split"] == sp_name]
        summary_rows.append({"split": sp_name, "model": "OLD_M43", **_agg(sub, prefix="old")})
        summary_rows.append({"split": sp_name, "model": "CORRECTED_M44", **_agg(sub, prefix="new")})

    with (M44_DIR / "m44_paired_summary.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(summary_rows[0].keys()))
        w.writeheader()
        w.writerows(summary_rows)

    held = [r for r in detail_rows if r["split"] == "M44_HELDOUT"]
    cats = list(dict.fromkeys(r["category"] for r in held))
    cat_rows: list[dict] = []
    for c in cats:
        sub = [r for r in held if r["category"] == c]
        mo = _agg(sub, prefix="old")
        mn = _agg(sub, prefix="new")
        cat_rows.append(
            {
                "category": c,
                "n": len(sub),
                "old_mae_proj": mo["mae_projected"],
                "new_mae_proj": mn["mae_projected"],
                "old_mae_conf": mo["mae_confirmed"],
                "new_mae_conf": mn["mae_confirmed"],
                "old_recall": mo["recall"],
                "new_recall": mn["recall"],
                "old_precision": mo["precision"],
                "new_precision": mn["precision"],
                "old_f1": mo["f1"],
                "new_f1": mn["f1"],
                "old_fn": mo["fn"],
                "new_fn": mn["fn"],
                "old_fp": mo["fp"],
                "new_fp": mn["fp"],
            }
        )

    with (M44_DIR / "m44_category_metrics.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(cat_rows[0].keys()))
        w.writeheader()
        w.writerows(cat_rows)

    credit_comp = [
        {"split": "M44_HELDOUT", "mode": "INCOMING_CREDIT_ENABLED (M44)", **_agg(held, prefix="new")},
        {"split": "M44_HELDOUT", "mode": "INCOMING_CREDIT_DISABLED (exclude_incoming=True)", **_agg(held, prefix="nocred")},
        {"split": "M44_HELDOUT", "mode": "OLD_M43_CREDIT_ENABLED", **_agg(held, prefix="old")},
    ]
    with (M44_DIR / "m44_incoming_credit_comparison.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(credit_comp[0].keys()))
        w.writeheader()
        w.writerows(credit_comp)

    unc_counts = {
        lvl: sum(1 for r in held if r["new_uncertainty"] == lvl) for lvl in ("HIGH", "MODERATE", "LOW")
    }

    charts = _generate_charts(M44_DIR, cat_rows)
    print("=== MILESTONE 4.4 BENCHMARK SUMMARY ===")
    for s in summary_rows:
        print(" ", s)
    print("Incoming-Order Credit Comparison (M44_HELDOUT):")
    for row in credit_comp:
        print(" ", row)
    print("Uncertainty Distribution (M44_HELDOUT):", unc_counts)
    print("Held-out Category Comparison:")
    for c in cat_rows:
        print(
            f"  {c['category']}: F1 {c['old_f1']} -> {c['new_f1']} | Rec {c['old_recall']} -> {c['new_recall']} | "
            f"FN {c['old_fn']}->{c['new_fn']}, FP {c['old_fp']}->{c['new_fp']} | ProjMAE {c['old_mae_proj']}->{c['new_mae_proj']} | ConfMAE {c['new_mae_conf']}"
        )
    print("Charts:", charts)


if __name__ == "__main__":
    main()
