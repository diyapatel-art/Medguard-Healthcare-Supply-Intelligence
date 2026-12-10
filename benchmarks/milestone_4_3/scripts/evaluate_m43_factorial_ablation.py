"""Evaluate Part 1 (Factorial Supplier-Delay Independence) & Part 2 (Controlled Ablations).

Outputs under benchmarks/milestone_4_3/:
- factorial_scenario_results.csv
- factorial_cell_summary.csv
- ablation_results.csv
"""

from contextlib import contextmanager
import csv
from datetime import date, timedelta
import math
from pathlib import Path
import statistics
import sys

ROOT_DIR = Path(__file__).resolve().parents[3]
BACKEND_DIR = ROOT_DIR / "backend"
M41_SCRIPTS = ROOT_DIR / "benchmarks" / "milestone_4_1" / "scripts"
M43_SCRIPTS = Path(__file__).resolve().parent

for p in (BACKEND_DIR, M41_SCRIPTS, M43_SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.core.database import build_engine  # noqa: E402
from app.models import Base  # noqa: E402
from app.models.facility import HealthcareFacility, Supplier  # noqa: E402
from app.models.inventory import ConsumptionHistory, InventoryRecord  # noqa: E402
from app.models.medicine import Medicine, MedicineBatch  # noqa: E402
from app.models.operations import ProcurementOrder, TransferRequest  # noqa: E402
import app.services.stockout_service as stockout_mod  # noqa: E402
from app.services.stockout_service import ConsumptionStats, predict_facility_medicine_stockout  # noqa: E402
from scenarios_m41 import (  # noqa: E402
    M41ScenarioSpec,
    PREDICTION_DATE,
    PREDICTION_DT,
    build_all_splits,
    simulate_ground_truth,
)
from scenarios_m43 import M43FactorialSpec, build_factorial_scenarios  # noqa: E402


def _clf(actual_urgent: bool, risk: str) -> str:
    alert = risk in {"CRITICAL", "HIGH"}
    if actual_urgent and alert:
        return "TP"
    if not actual_urgent and alert:
        return "FP"
    if actual_urgent and not alert:
        return "FN"
    return "TN"


def _agg(rows: list[dict], *, err_key: str = "abs_error", out_key: str = "outcome") -> dict:
    errs = [float(r[err_key]) for r in rows if r[err_key] not in (None, "", "None")]
    mae = round(sum(errs) / len(errs), 2) if errs else 0.0
    rmse = round(math.sqrt(sum(e * e for e in errs) / len(errs)), 2) if errs else 0.0
    tp = sum(1 for r in rows if r[out_key] == "TP")
    fp = sum(1 for r in rows if r[out_key] == "FP")
    fn = sum(1 for r in rows if r[out_key] == "FN")
    tn = sum(1 for r in rows if r[out_key] == "TN")
    prec = round(tp / (tp + fp), 3) if (tp + fp) else 0.0
    rec = round(tp / (tp + fn), 3) if (tp + fn) else 0.0
    f1 = round(2 * prec * rec / (prec + rec), 3) if (prec + rec) else 0.0
    spec = round(tn / (tn + fp), 3) if (tn + fp) else 0.0
    return {
        "n": len(rows),
        "comparable_time_n": len(errs),
        "mae_days": mae,
        "rmse_days": rmse,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": prec,
        "recall": rec,
        "specificity": spec,
        "f1": f1,
    }


def _naive_zero_pad_stats(
    dated_rows: list[tuple[date, int]],
    *,
    today: date,
    window_days: int = 30,
    min_verification_age_days=None,
    max_verification_age_days=None,
    excluded_unverified: int = 0,
) -> ConsumptionStats:
    """Exact pre-M4.2 unconditional calendar zero-padding stats for ablation comparison."""
    if not dated_rows:
        return ConsumptionStats(0, 0, 0, 0.0, 0.0, 0.0, reporting_status="INSUFFICIENT")
    totals: dict[date, int] = {}
    for ud, q in dated_rows:
        totals[ud] = totals.get(ud, 0) + q
    min_d, max_d = min(totals), max(totals)
    start_d = max(min_d, today - timedelta(days=window_days))
    end_d = today if max_d == today else max(max_d, today - timedelta(days=1))
    if (end_d - start_d).days + 1 > window_days:
        start_d = end_d - timedelta(days=window_days - 1)
    series: list[int] = []
    cur = start_d
    while cur <= end_d:
        series.append(totals.get(cur, 0))
        cur += timedelta(days=1)
    n = len(series)
    total = sum(series)
    mean_v = total / n
    std_v = statistics.stdev(series) if n >= 2 else 0.0
    cv_v = (std_v / mean_v) if mean_v > 0 else 0.0
    zf = sum(1 for v in series if v == 0) / n
    r7 = sum(series[-7:]) / len(series[-7:])
    rate = mean_v
    shift = False
    if n >= 10 and zf < 0.45 and mean_v > 0:
        if r7 >= mean_v * 1.25 and (r7 - mean_v) >= 0.4 * std_v:
            rate = ((1.0 - stockout_mod.RECENT_SHIFT_BLEND) * mean_v) + (stockout_mod.RECENT_SHIFT_BLEND * r7)
            shift = True
    return ConsumptionStats(
        days_observed=n,
        logged_event_days=len(totals),
        total_consumed=total,
        avg_daily_consumption=round(rate, 2),
        demand_std_dev=round(std_v, 2),
        demand_cv=round(cv_v, 3),
        zero_demand_fraction=round(zf, 3),
        recent_7d_avg=round(r7, 2),
        regime_shift_detected=shift,
        reporting_status="INTERMITTENT" if zf >= 0.45 else "COMPLETE",
    )


@contextmanager
def _ablation_context(mode: str):
    orig_rel_thr = stockout_mod.SUPPLIER_RELIABILITY_FRAGILITY_THRESHOLD
    orig_blend = stockout_mod.RECENT_SHIFT_BLEND
    orig_lead_buf = stockout_mod.LEAD_TIME_ALERT_BUFFER_DAYS
    orig_z = stockout_mod.Z_SCORE_95
    orig_stats_fn = stockout_mod._stats_from_dated_rows
    try:
        if mode == "NO_SUPPLIER_RELIABILITY":
            stockout_mod.SUPPLIER_RELIABILITY_FRAGILITY_THRESHOLD = 0.0
        elif mode == "NO_RECENT_TREND":
            stockout_mod.RECENT_SHIFT_BLEND = 0.0
        elif mode == "NO_LEAD_UNCERTAINTY_SLACK":
            stockout_mod.LEAD_TIME_ALERT_BUFFER_DAYS = 0.0
            stockout_mod.Z_SCORE_95 = 0.0
        elif mode == "NO_REPORTING_GUARD":
            stockout_mod._stats_from_dated_rows = _naive_zero_pad_stats
        yield
    finally:
        stockout_mod.SUPPLIER_RELIABILITY_FRAGILITY_THRESHOLD = orig_rel_thr
        stockout_mod.RECENT_SHIFT_BLEND = orig_blend
        stockout_mod.LEAD_TIME_ALERT_BUFFER_DAYS = orig_lead_buf
        stockout_mod.Z_SCORE_95 = orig_z
        stockout_mod._stats_from_dated_rows = orig_stats_fn


def _eval_one_spec(
    SessionLocal,
    spec: M41ScenarioSpec,
    idx: int,
    *,
    verification_age_days: int = 1,
    exclude_incoming: bool = False,
) -> dict:
    with SessionLocal() as db:
        sup = Supplier(
            supplier_code=f"SUP-F-{idx}",
            name=f"Fac Supplier {idx} [SYNTHETIC]",
            average_lead_time_days=spec.configured_lead_time_days,
            reliability_score=spec.supplier_reliability_score,
            supports_cold_chain=True,
            is_active=True,
        )
        fac = HealthcareFacility(
            facility_code=f"FAC-F-{idx:04d}",
            name=f"Fac Clinic {idx} [SYNTHETIC]",
            facility_type="PHC",
            district="Factorial",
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
            facility_code=f"HUB-F-{idx:04d}",
            name=f"Fac Hub {idx} [SYNTHETIC]",
            facility_type="WAREHOUSE",
            district="Factorial",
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
            medicine_code=f"MED-F-{idx:04d}",
            name=f"Fac Med {idx}",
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

        b_val = MedicineBatch(
            medicine_id=med.id,
            supplier_id=sup.id,
            batch_number=f"B-F-V-{idx}",
            manufacturing_date=PREDICTION_DATE - timedelta(days=90),
            expiry_date=PREDICTION_DATE + timedelta(days=240),
            is_valid=True,
        )
        db.add(b_val)
        db.flush()

        db.add(
            InventoryRecord(
                facility_id=fac.id,
                medicine_id=med.id,
                batch_id=b_val.id,
                quantity_on_hand=spec.initial_confirmed_stock,
                reserved_quantity=0,
                quarantined_quantity=0,
                safety_stock_level=spec.safety_stock_level,
                last_verified_at=PREDICTION_DT - timedelta(days=verification_age_days),
                verification_status="STALE" if verification_age_days >= 30 else "VERIFIED",
                is_transferable_confirmed=verification_age_days < 30,
            )
        )
        if spec.excluded_unverified_stock > 0:
            b_q = MedicineBatch(
                medicine_id=med.id,
                supplier_id=sup.id,
                batch_number=f"B-F-Q-{idx}",
                manufacturing_date=PREDICTION_DATE - timedelta(days=90),
                expiry_date=PREDICTION_DATE + timedelta(days=240),
                is_valid=True,
            )
            db.add(b_q)
            db.flush()
            db.add(
                InventoryRecord(
                    facility_id=fac.id,
                    medicine_id=med.id,
                    batch_id=b_q.id,
                    quantity_on_hand=spec.excluded_unverified_stock,
                    reserved_quantity=0,
                    quarantined_quantity=spec.excluded_unverified_stock,
                    safety_stock_level=0,
                    last_verified_at=PREDICTION_DT - timedelta(days=verification_age_days),
                    verification_status="QUARANTINED",
                    is_transferable_confirmed=False,
                )
            )
        for day_off, qty in spec.history_series_past_30d:
            db.add(
                ConsumptionHistory(
                    facility_id=fac.id,
                    medicine_id=med.id,
                    usage_date=PREDICTION_DATE - timedelta(days=day_off),
                    quantity_consumed=qty,
                    is_synthetic_demo=True,
                )
            )
        for o_idx, (exp_off, qty, kind) in enumerate(spec.scheduled_incoming_known_at_t0, start=1):
            if kind == "PO":
                db.add(
                    ProcurementOrder(
                        order_code=f"PO-F-{idx}-{o_idx}",
                        facility_id=fac.id,
                        medicine_id=med.id,
                        supplier_id=sup.id,
                        quantity_ordered=qty,
                        estimated_cost_inr=qty * 10.0,
                        expected_delivery_at=PREDICTION_DT + timedelta(days=exp_off),
                        status="ORDERED",
                    )
                )
            else:
                db.add(
                    TransferRequest(
                        request_code=f"TR-F-{idx}-{o_idx}",
                        source_facility_id=hub.id,
                        destination_facility_id=fac.id,
                        medicine_id=med.id,
                        batch_id=b_val.id,
                        quantity_requested=qty,
                        urgency="HIGH",
                        status="APPROVED",
                        estimated_travel_minutes=45 if exp_off == 0 else 600,
                    )
                )
        db.flush()
        res = predict_facility_medicine_stockout(
            db,
            facility=fac,
            medicine=med,
            reference_now=PREDICTION_DT,
            exclude_incoming=exclude_incoming,
        )
        db.rollback()
        return res


def run_factorial_and_ablation(out_dir: Path) -> dict:
    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, class_=Session)

    factorial_specs: list[M43FactorialSpec] = build_factorial_scenarios()
    fact_rows: list[dict] = []

    for idx, fspec in enumerate(factorial_specs, start=1):
        pred = _eval_one_spec(SessionLocal, fspec.spec, idx, verification_age_days=fspec.verification_age_days)
        act_d, _unmet, act_urgent = simulate_ground_truth(fspec.spec)
        pred_d = pred["estimated_days_until_stockout"]
        err = (
            round(abs(pred_d - act_d), 2)
            if (act_d is not None and pred_d is not None and pred["risk_category"] != "INSUFFICIENT_DATA")
            else None
        )
        outcome = _clf(act_urgent, pred["risk_category"])
        fact_rows.append(
            {
                "split": fspec.split,
                "seed": fspec.seed,
                "scenario_id": fspec.scenario_id,
                "supplier_reliability_tier": fspec.supplier_reliability_tier,
                "supplier_reliability_score": fspec.supplier_reliability_score,
                "actual_delay_tier": fspec.actual_delay_tier,
                "actual_delay_days": fspec.actual_delay_days,
                "demand_pattern": fspec.demand_pattern,
                "reporting_regime": fspec.reporting_regime,
                "incoming_order_type": fspec.incoming_order_type,
                "initial_confirmed_stock": fspec.spec.initial_confirmed_stock,
                "actual_days": act_d,
                "actual_urgent": act_urgent,
                "pred_avg_daily": pred["avg_daily_consumption"],
                "pred_days": pred_d,
                "risk_category": pred["risk_category"],
                "data_reliability": pred["data_reliability"],
                "uncertainty_level": pred["uncertainty_level"],
                "abs_error": err,
                "outcome": outcome,
            }
        )

    with (out_dir / "factorial_scenario_results.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(fact_rows[0].keys()))
        w.writeheader()
        w.writerows(fact_rows)

    # Aggregate factorial breakdown across untouched split (plus combined)
    untouched = [r for r in fact_rows if r["split"] == "FACTORIAL_UNTOUCHED"]
    cell_summary: list[dict] = []

    def _add_group(group_type: str, group_key: str, sub: list[dict]) -> None:
        m = _agg(sub)
        cell_summary.append({"group_type": group_type, "group_key": group_key, **m})

    _add_group("overall", "FACTORIAL_UNTOUCHED_ALL", untouched)
    for rel in ("high", "medium", "low"):
        for dly in ("none", "moderate", "severe"):
            sub = [r for r in untouched if r["supplier_reliability_tier"] == rel and r["actual_delay_tier"] == dly]
            _add_group("rel_x_delay", f"rel={rel}|delay={dly}", sub)

    # Highlight the 4 canonical PO-involved combinations explicitly (incoming != none)
    po_untouched = [r for r in untouched if r["incoming_order_type"] != "none"]
    for label, cond in [
        ("high_rel_x_ontime_po", lambda r: r["supplier_reliability_tier"] == "high" and r["actual_delay_days"] == 0),
        ("high_rel_x_delayed_po", lambda r: r["supplier_reliability_tier"] == "high" and r["actual_delay_days"] > 0),
        ("low_rel_x_ontime_po", lambda r: r["supplier_reliability_tier"] == "low" and r["actual_delay_days"] == 0),
        ("low_rel_x_severe_delay_po", lambda r: r["supplier_reliability_tier"] == "low" and r["actual_delay_days"] >= 7),
    ]:
        _add_group("canonical_po_cell", label, [r for r in po_untouched if cond(r)])

    for pat in ("stable", "intermittent", "rising", "volatile"):
        _add_group("demand_pattern", pat, [r for r in untouched if r["demand_pattern"] == pat])
    for rep in ("complete", "delayed", "missing"):
        _add_group("reporting_regime", rep, [r for r in untouched if r["reporting_regime"] == rep])
    for inc in ("none", "scheduled", "delayed", "partially_fulfilled"):
        _add_group("incoming_order_type", inc, [r for r in untouched if r["incoming_order_type"] == inc])

    with (out_dir / "factorial_cell_summary.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(cell_summary[0].keys()))
        w.writeheader()
        w.writerows(cell_summary)

    # Part 2: Controlled Ablations over BOTH FINAL_TEST (40) and FACTORIAL_UNTOUCHED (432)
    m41_fin = build_all_splits()["FINAL_TEST"]
    eval_sets = [
        ("M41_FINAL_TEST_40", [(s, 1) for s in m41_fin]),
        ("M43_FACTORIAL_UNTOUCHED_432", [(f.spec, f.verification_age_days) for f in factorial_specs if f.split == "FACTORIAL_UNTOUCHED"]),
    ]
    modes = [
        "FULL_M42",
        "NO_SUPPLIER_RELIABILITY",
        "NO_RECENT_TREND",
        "NO_LEAD_UNCERTAINTY_SLACK",
        "NO_REPORTING_GUARD",
        "NO_INCOMING_ORDERS",
    ]
    ablation_rows: list[dict] = []
    baseline_refs: dict[str, dict] = {}

    for ds_name, items in eval_sets:
        for mode in modes:
            run_rows: list[dict] = []
            excl_inc = (mode == "NO_INCOMING_ORDERS")
            with _ablation_context(mode):
                for j, (sp, v_age) in enumerate(items, start=1):
                    pred = _eval_one_spec(SessionLocal, sp, 10000 + j, verification_age_days=v_age, exclude_incoming=excl_inc)
                    act_d, _u, act_urg = simulate_ground_truth(sp)
                    pd = pred["estimated_days_until_stockout"]
                    err = (
                        round(abs(pd - act_d), 2)
                        if (act_d is not None and pd is not None and pred["risk_category"] != "INSUFFICIENT_DATA")
                        else None
                    )
                    run_rows.append({"abs_error": err, "outcome": _clf(act_urg, pred["risk_category"])})
            m = _agg(run_rows)
            if mode == "FULL_M42":
                baseline_refs[ds_name] = m
            ref = baseline_refs[ds_name]
            ablation_rows.append(
                {
                    "dataset": ds_name,
                    "ablation_mode": mode,
                    **m,
                    "delta_mae_vs_full": round(m["mae_days"] - ref["mae_days"], 2),
                    "delta_recall_vs_full": round(m["recall"] - ref["recall"], 3),
                    "delta_precision_vs_full": round(m["precision"] - ref["precision"], 3),
                    "delta_f1_vs_full": round(m["f1"] - ref["f1"], 3),
                    "delta_fp_vs_full": m["fp"] - ref["fp"],
                    "delta_fn_vs_full": m["fn"] - ref["fn"],
                }
            )

    with (out_dir / "ablation_results.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(ablation_rows[0].keys()))
        w.writeheader()
        w.writerows(ablation_rows)

    return {"factorial_count": len(fact_rows), "cell_summary": cell_summary, "ablation_rows": ablation_rows}
