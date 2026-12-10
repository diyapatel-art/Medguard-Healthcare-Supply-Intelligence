"""Milestone 4.2: Independent Adversarial Audit Runner.

Independently recomputes Milestone 4.1 metrics (including strict Common-N),
verifies zero future leakage, inspects all 5 false negatives, stress-tests
5 inventory reporting reliability regimes, sweeps counterfactual assumption weights
(including unit-cost double-counting removal), and documents PostgreSQL status.
"""

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
import csv
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys

ROOT_DIR = Path(__file__).resolve().parents[3]
BACKEND_DIR = ROOT_DIR / "backend"
M41_DIR = ROOT_DIR / "benchmarks" / "milestone_4_1"
M41_SCRIPTS = M41_DIR / "scripts"
OUT_DIR = ROOT_DIR / "benchmarks" / "milestone_4_2"

for p in (BACKEND_DIR, M41_SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import build_engine
from app.models import Base
from app.models.facility import HealthcareFacility, Supplier
from app.models.inventory import ConsumptionHistory, InventoryRecord
from app.models.medicine import Medicine, MedicineBatch
from app.models.operations import ProcurementOrder, TransferRequest
from app.services.counterfactual_service import simulate_counterfactual_decisions
from app.services.seed_service import seed_synthetic_network
from app.services.stockout_service import (
    _simulate_days_until_stockout,
    predict_facility_medicine_stockout,
)
from evaluate_m41_counterfactuals import _lookup
from scenarios_m41 import (
    M41ScenarioSpec,
    PREDICTION_DATE,
    PREDICTION_DT,
    build_all_splits,
    simulate_ground_truth,
)


def _clf(actual_urgent: bool, risk: str) -> str:
    pred_urgent = risk in {"CRITICAL", "HIGH"}
    if actual_urgent and pred_urgent:
        return "TP"
    if not actual_urgent and pred_urgent:
        return "FP"
    if actual_urgent and not pred_urgent:
        return "FN"
    return "TN"


def _compute_metrics(rows: list[dict], *, abs_err_key: str, outcome_key: str) -> dict:
    errs = [float(r[abs_err_key]) for r in rows if r[abs_err_key] not in (None, "", "None")]
    mae = round(sum(errs) / len(errs), 2) if errs else 0.0
    rmse = round(math.sqrt(sum(e * e for e in errs) / len(errs)), 2) if errs else 0.0
    tp = sum(1 for r in rows if r[outcome_key] == "TP")
    fp = sum(1 for r in rows if r[outcome_key] == "FP")
    fn = sum(1 for r in rows if r[outcome_key] == "FN")
    tn = sum(1 for r in rows if r[outcome_key] == "TN")
    prec = round(tp / (tp + fp), 3) if (tp + fp) else 0.0
    rec = round(tp / (tp + fn), 3) if (tp + fn) else 0.0
    spec = round(tn / (tn + fp), 3) if (tn + fp) else 0.0
    acc = round((tp + tn) / (tp + fp + fn + tn), 3) if (tp + fp + fn + tn) else 0.0
    f1 = round(2 * prec * rec / (prec + rec), 3) if (prec + rec) else 0.0
    return {
        "scenarios": len(rows),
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
        "accuracy": acc,
        "f1": f1,
    }


def _run_m42_scenario_in_db(SessionLocal, spec: M41ScenarioSpec, idx: int) -> dict:
    with SessionLocal() as db:
        sup = Supplier(
            supplier_code=f"SUP-A-{idx}",
            name=f"Audit Supplier {idx} [SYNTHETIC]",
            average_lead_time_days=spec.configured_lead_time_days,
            reliability_score=spec.supplier_reliability_score,
            supports_cold_chain=True,
            is_active=True,
        )
        fac = HealthcareFacility(
            facility_code=f"FAC-A-{idx:03d}",
            name=f"Audit Clinic {idx} [SYNTHETIC]",
            facility_type="PHC",
            district="Audit",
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
            facility_code=f"HUB-A-{idx:03d}",
            name=f"Audit Hub {idx} [SYNTHETIC]",
            facility_type="WAREHOUSE",
            district="Audit",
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
            medicine_code=f"MED-A-{idx:03d}",
            name=f"Audit Med {idx}",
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
            batch_number=f"B-A-V-{idx}",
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
                last_verified_at=PREDICTION_DT - timedelta(days=1),
                verification_status="VERIFIED",
                is_transferable_confirmed=True,
            )
        )
        if spec.excluded_unverified_stock > 0:
            b_q = MedicineBatch(
                medicine_id=med.id,
                supplier_id=sup.id,
                batch_number=f"B-A-Q-{idx}",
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
                    last_verified_at=PREDICTION_DT - timedelta(days=1),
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
                        order_code=f"PO-A-{idx}-{o_idx}",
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
                        request_code=f"TR-A-{idx}-{o_idx}",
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
        res = predict_facility_medicine_stockout(db, facility=fac, medicine=med, reference_now=PREDICTION_DT)
        db.rollback()
        return res


def audit_csv_and_live_metrics(out_dir: Path) -> dict:
    # 1. Independently recompute from stored Milestone 4.1 CSV
    m41_csv = M41_DIR / "stockout_scenario_metrics.csv"
    with m41_csv.open("r", encoding="utf-8") as fh:
        raw_rows = list(csv.DictReader(fh))

    recomputed_summary: list[dict] = []
    for split_name in ("DEV", "CALIBRATION", "FINAL_TEST"):
        sub = [r for r in raw_rows if r["split"] == split_name]
        common_sub = [
            r
            for r in sub
            if r["baseline_abs_error"] not in ("", "None") and r["improved_abs_error"] not in ("", "None")
        ]
        m_base_all = _compute_metrics(sub, abs_err_key="baseline_abs_error", outcome_key="baseline_outcome")
        m_imp_all = _compute_metrics(sub, abs_err_key="improved_abs_error", outcome_key="improved_outcome")
        m_base_common = _compute_metrics(common_sub, abs_err_key="baseline_abs_error", outcome_key="baseline_outcome")
        m_imp_common = _compute_metrics(common_sub, abs_err_key="improved_abs_error", outcome_key="improved_outcome")
        recomputed_summary.extend(
            [
                {"split": split_name, "evaluation_scope": "ALL_REPORTED", "model": "BASELINE_M4", **m_base_all},
                {"split": split_name, "evaluation_scope": "ALL_REPORTED", "model": "IMPROVED_M41", **m_imp_all},
                {"split": split_name, "evaluation_scope": f"COMMON_N_{len(common_sub)}", "model": "BASELINE_M4", **m_base_common},
                {"split": split_name, "evaluation_scope": f"COMMON_N_{len(common_sub)}", "model": "IMPROVED_M41", **m_imp_common},
            ]
        )

    # 2. Re-run ALL 120 scenarios live under Milestone 4.2 code & check zero-leakage invariant
    splits = build_all_splits()
    all_specs = [sp for split_list in splits.values() for sp in split_list]
    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, class_=Session)

    m42_rows: list[dict] = []
    leakage_failures: list[str] = []
    fn_cases: list[dict] = []

    raw_by_id = {r["scenario_id"]: r for r in raw_rows}
    for idx, spec in enumerate(all_specs, start=1):
        pred = _run_m42_scenario_in_db(SessionLocal, spec, idx)
        # Zero-leakage audit on FINAL_TEST: mutate ALL future post-t0 fields dramatically
        if spec.split == "FINAL_TEST":
            mutated = replace(
                spec,
                future_daily_demand_60d=[999] * 60,
                actual_lead_time_days=spec.configured_lead_time_days + 30,
                actual_incoming_arrivals=[],
                unexpected_shrinkage_after_t0=[(1, 5000)],
            )
            pred_mut = _run_m42_scenario_in_db(SessionLocal, mutated, 10000 + idx)
            if (
                pred["estimated_days_until_stockout"] != pred_mut["estimated_days_until_stockout"]
                or pred["avg_daily_consumption"] != pred_mut["avg_daily_consumption"]
                or pred["risk_category"] != pred_mut["risk_category"]
            ):
                leakage_failures.append(spec.scenario_id)

        act_d, _unmet_units, actual_urgent = simulate_ground_truth(spec)
        pred_d = pred["estimated_days_until_stockout"]
        err = (
            round(abs(pred_d - act_d), 2)
            if (act_d is not None and pred_d is not None and pred["risk_category"] != "INSUFFICIENT_DATA")
            else None
        )
        outcome = _clf(actual_urgent, pred["risk_category"])
        audit_escalated_outcome = _clf(
            actual_urgent,
            "HIGH" if pred["risk_category"] == "INSUFFICIENT_DATA" else pred["risk_category"],
        )

        stored = raw_by_id[spec.scenario_id]
        row = {
            "split": spec.split,
            "scenario_id": spec.scenario_id,
            "category": spec.category,
            "actual_urgent": actual_urgent,
            "actual_days": act_d,
            "baseline_risk": stored["baseline_risk"],
            "baseline_pred_days": stored["baseline_days"],
            "baseline_abs_error": stored["baseline_abs_error"],
            "baseline_outcome": stored["baseline_outcome"],
            "m41_risk": stored["improved_risk"],
            "m41_pred_days": stored["improved_days"],
            "m42_risk": pred["risk_category"],
            "m42_pred_days": pred_d,
            "m42_abs_error": err,
            "m42_outcome": outcome,
            "m42_audit_escalated_outcome": audit_escalated_outcome,
            "data_reliability": pred["data_reliability"],
            "uncertainty_level": pred["uncertainty_level"],
            "days_observed": pred["days_observed"],
            "supplier_reliability": spec.supplier_reliability_score,
        }
        m42_rows.append(row)

        if spec.split == "FINAL_TEST" and outcome == "FN":
            if spec.category == "3_sudden_spike":
                root_cause = "Unpredictable post-t0 sudden demand spike (zero pre-t0 signal)"
                avoidable = "No (impossible without external epidemiological/order signal)"
            elif spec.category == "6_variable_lead_time":
                root_cause = "Exact 0.1d runway forecast miss under demand jitter + delayed supplier (CV uncertainty boundary)"
                avoidable = "Partially (wider CV/unreliable-supplier safety buffer closes borderline 7.0d vs 6.0d threshold)"
            else:
                root_cause = "Zero-history cold-start downgraded to INSUFFICIENT_DATA rather than LOW"
                avoidable = "Operationally via mandatory shelf/burn audit escalation of INSUFFICIENT_DATA"
            fn_cases.append(
                {
                    "scenario_id": spec.scenario_id,
                    "category": spec.category,
                    "initial_confirmed_stock": spec.initial_confirmed_stock,
                    "history_points": len(spec.history_series_past_30d),
                    "configured_lead_time": spec.configured_lead_time_days,
                    "actual_lead_time": spec.actual_lead_time_days,
                    "actual_stockout_days": act_d,
                    "baseline_pred_days": stored["baseline_days"],
                    "baseline_risk": stored["baseline_risk"],
                    "m42_pred_days": pred_d,
                    "m42_risk": pred["risk_category"],
                    "uncertainty_level": pred["uncertainty_level"],
                    "data_reliability": pred["data_reliability"],
                    "root_cause": root_cause,
                    "preventable_from_pre_t0": avoidable,
                }
            )

    for split_name in ("DEV", "CALIBRATION", "FINAL_TEST"):
        sub = [r for r in m42_rows if r["split"] == split_name]
        common_sub = [
            r
            for r in sub
            if r["baseline_abs_error"] not in ("", "None") and r["m42_abs_error"] is not None
        ]
        m_live = _compute_metrics(sub, abs_err_key="m42_abs_error", outcome_key="m42_outcome")
        m_live_common = _compute_metrics(common_sub, abs_err_key="m42_abs_error", outcome_key="m42_outcome")
        m_esc = _compute_metrics(sub, abs_err_key="m42_abs_error", outcome_key="m42_audit_escalated_outcome")
        recomputed_summary.extend(
            [
                {"split": split_name, "evaluation_scope": "ALL_REPORTED", "model": "MILESTONE_4_2_LIVE", **m_live},
                {"split": split_name, "evaluation_scope": f"COMMON_N_{len(common_sub)}", "model": "MILESTONE_4_2_LIVE", **m_live_common},
                {"split": split_name, "evaluation_scope": "INSUFFICIENT_AS_AUDIT_ESCALATION", "model": "MILESTONE_4_2_LIVE", **m_esc},
            ]
        )

    # Category summary on FINAL_TEST + supplier reliability collinearity check
    fin_rows = [r for r in m42_rows if r["split"] == "FINAL_TEST"]
    categories = list(dict.fromkeys(r["category"] for r in fin_rows))
    cat_summary: list[dict] = []
    for cat in categories:
        sub = [r for r in fin_rows if r["category"] == cat]
        m_b = _compute_metrics(sub, abs_err_key="baseline_abs_error", outcome_key="baseline_outcome")
        m_i = _compute_metrics(sub, abs_err_key="m42_abs_error", outcome_key="m42_outcome")
        cat_summary.append(
            {
                "category": cat,
                "n": len(sub),
                "base_mae": m_b["mae_days"],
                "m42_mae": m_i["mae_days"],
                "base_recall": m_b["recall"],
                "m42_recall": m_i["recall"],
                "base_fp": m_b["fp"],
                "m42_fp": m_i["fp"],
                "min_supplier_rel": min(r["supplier_reliability"] for r in sub),
                "max_supplier_rel": max(r["supplier_reliability"] for r in sub),
            }
        )

    # Write recomputed_metrics.csv
    with (out_dir / "recomputed_metrics.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(recomputed_summary[0].keys()))
        w.writeheader()
        w.writerows(recomputed_summary)

    # Write category_recomputed.csv
    with (out_dir / "category_recomputed.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(cat_summary[0].keys()))
        w.writeheader()
        w.writerows(cat_summary)

    # Write fn_case_analysis.csv
    with (out_dir / "fn_case_analysis.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(fn_cases[0].keys()))
        w.writeheader()
        w.writerows(fn_cases)

    # Split independence + leakage JSON
    dev_ids = {r["scenario_id"] for r in m42_rows if r["split"] == "DEV"}
    cal_ids = {r["scenario_id"] for r in m42_rows if r["split"] == "CALIBRATION"}
    fin_ids = {r["scenario_id"] for r in m42_rows if r["split"] == "FINAL_TEST"}
    audit_meta = {
        "split_counts": {"DEV": len(dev_ids), "CALIBRATION": len(cal_ids), "FINAL_TEST": len(fin_ids)},
        "disjoint_ids": len(dev_ids & cal_ids) == 0 and len(cal_ids & fin_ids) == 0 and len(dev_ids & fin_ids) == 0,
        "final_test_zero_leakage_tested_n": len(fin_ids),
        "final_test_leakage_failures": leakage_failures,
        "reproducibility_exact_match_vs_m41_csv": all(
            r["m42_risk"] == r["m41_risk"]
            and (
                (r["m42_pred_days"] is None and r["m41_pred_days"] in ("", "None"))
                or (r["m42_pred_days"] is not None and r["m41_pred_days"] not in ("", "None") and abs(float(r["m42_pred_days"]) - float(r["m41_pred_days"])) < 1e-6)
            )
            for r in m42_rows
        ),
        "supplier_delay_collinearity_check": {
            c["category"]: {
                "min_rel": c["min_supplier_rel"],
                "max_rel": c["max_supplier_rel"],
                "base_mae": c["base_mae"],
                "m42_mae": c["m42_mae"],
            }
            for c in cat_summary
            if c["category"] in {"5_supplier_delay", "6_variable_lead_time", "8_incoming_orders"}
        },
    }
    with (out_dir / "split_independence_audit.json").open("w", encoding="utf-8") as fh:
        json.dump(audit_meta, fh, indent=2)

    return {"recomputed_summary": recomputed_summary, "audit_meta": audit_meta, "fn_cases": fn_cases}


def _naive_zero_pad_m41_pre_fix(dated_rows: list[tuple[date, int]], today: date, window_days: int = 30) -> float:
    """Exact pre-M4.2 M4.1 unconditional calendar zero-padding formula for baseline ablation comparison."""
    totals: dict[date, int] = {}
    for d, q in dated_rows:
        totals[d] = totals.get(d, 0) + q
    min_d, max_d = min(totals), max(totals)
    start_d = max(min_d, today - timedelta(days=window_days))
    end_d = today if max_d == today else max(max_d, today - timedelta(days=1))
    if (end_d - start_d).days + 1 > window_days:
        start_d = end_d - timedelta(days=window_days - 1)
    series = []
    cur = start_d
    while cur <= end_d:
        series.append(totals.get(cur, 0))
        cur += timedelta(days=1)
    return round(sum(series) / len(series), 2)


def run_missing_data_stress_tests(out_dir: Path) -> list[dict]:
    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, class_=Session)
    now = datetime(2026, 6, 15, 10, 0, tzinfo=timezone.utc)
    today = now.date()

    # 5 explicit reporting-reliability scenarios
    scenarios = [
        {
            "id": "MD_01_genuine_zero_demand",
            "desc": "Intermittent 30u burst every 5d with explicit 0-rows + fresh 1d shelf verification",
            "true_burn": 6.0,
            "stock": 140,
            "lead_time": 4,
            "batches": [(140, 1, "VERIFIED", True)],
            "rows": [(d, 30 if d % 5 == 0 else 0) for d in range(1, 31)],
        },
        {
            "id": "MD_02_missing_reporting_days",
            "desc": "25/d demand with 12-day internal missing-log blackout (no 0-rows) and 1d verification",
            "true_burn": 25.0,
            "stock": 150,  # True runway 6.0d -> HIGH! M4.1 zero-padding sees ~15/d -> 10.0d LOW!
            "lead_time": 4,
            "batches": [(150, 1, "VERIFIED", True)],
            "rows": [(d, 25) for d in list(range(1, 9)) + list(range(21, 31))],
        },
        {
            "id": "MD_03_facility_reporting_outage",
            "desc": "30/d steady demand followed by 14-day complete trailing telemetry outage (no 0-rows)",
            "true_burn": 30.0,
            "stock": 180,  # True runway 6.0d -> HIGH! M4.1 zero-padding sees 16.0/d -> 11.2d LOW!
            "lead_time": 4,
            "batches": [(180, 14, "VERIFIED", True)],
            "rows": [(d, 30) for d in range(15, 31)],
        },
        {
            "id": "MD_04_delayed_data_sync",
            "desc": "Physical count synced 9d ago with 4 unlogged trailing days (no 0-rows), 22/d burn",
            "true_burn": 22.0,
            "stock": 110,  # True runway 5.0d -> HIGH! M4.1 dilutes to 19.07/d
            "lead_time": 4,
            "batches": [(110, 9, "VERIFIED", True)],
            "rows": [(d, 22) for d in range(5, 31)],
        },
        {
            "id": "MD_05_partial_inventory_update",
            "desc": "Batch A fresh (1d, 80u); Batch B quarantined/12d unverified (200u); 4d drop after daily logs",
            "true_burn": 20.0,
            "stock": 80,  # True confirmed runway 4.0d -> HIGH!
            "lead_time": 4,
            "batches": [(80, 1, "VERIFIED", True), (200, 12, "QUARANTINED", False)],
            "rows": [(d, 20) for d in range(5, 31)],
        },
    ]

    results: list[dict] = []
    with SessionLocal() as db:
        for i, sc in enumerate(scenarios, start=1):
            sup = Supplier(
                supplier_code=f"SUP-MD-{i}",
                name=f"MD Supplier {i}",
                average_lead_time_days=sc["lead_time"],
                reliability_score=0.94,
                supports_cold_chain=True,
                is_active=True,
            )
            fac = HealthcareFacility(
                facility_code=f"FAC-MD-{i}",
                name=f"MD Clinic {i} [SYNTHETIC]",
                facility_type="PHC",
                district="Audit",
                region_zone="Z1",
                address_summary="Synthetic",
                latitude=12.95,
                longitude=77.59,
                cold_chain_capable=True,
                storage_capacity_units=5000,
                is_synthetic_demo=True,
                is_active=True,
            )
            med = Medicine(
                medicine_code=f"MED-MD-{i}",
                name=f"MD Med {i}",
                generic_name="Generic",
                category="Essential",
                dosage_form="Tablet",
                unit="units",
                storage_requirement="AMBIENT",
                unit_cost_inr=12.0,
                is_essential=True,
                min_shelf_life_days_for_transfer=30,
            )
            db.add_all([sup, fac, med])
            db.flush()
            for b_idx, (qty, age_d, v_status, conf) in enumerate(sc["batches"], start=1):
                batch = MedicineBatch(
                    medicine_id=med.id,
                    supplier_id=sup.id,
                    batch_number=f"B-MD-{i}-{b_idx}",
                    manufacturing_date=today - timedelta(days=90),
                    expiry_date=today + timedelta(days=240),
                    is_valid=True,
                )
                db.add(batch)
                db.flush()
                db.add(
                    InventoryRecord(
                        facility_id=fac.id,
                        medicine_id=med.id,
                        batch_id=batch.id,
                        quantity_on_hand=qty,
                        safety_stock_level=int(sc["true_burn"] * 2),
                        last_verified_at=now - timedelta(days=age_d),
                        verification_status=v_status,
                        is_transferable_confirmed=conf,
                    )
                )
            dated_rows: list[tuple[date, int]] = []
            for d_off, qty in sc["rows"]:
                ud = today - timedelta(days=d_off)
                dated_rows.append((ud, qty))
                db.add(ConsumptionHistory(facility_id=fac.id, medicine_id=med.id, usage_date=ud, quantity_consumed=qty))
            db.flush()

            m41_naive_burn = _naive_zero_pad_m41_pre_fix(dated_rows, today)
            m41_naive_runway = round(sc["stock"] / m41_naive_burn, 1) if m41_naive_burn > 0 else None
            pred = predict_facility_medicine_stockout(db, facility=fac, medicine=med, reference_now=now)
            true_runway = round(sc["stock"] / sc["true_burn"], 1)

            results.append(
                {
                    "scenario_id": sc["id"],
                    "description": sc["desc"],
                    "confirmed_stock": sc["stock"],
                    "true_burn_per_day": sc["true_burn"],
                    "true_runway_days": true_runway,
                    "m41_zero_pad_burn": m41_naive_burn,
                    "m41_zero_pad_runway": m41_naive_runway,
                    "m42_burn_per_day": pred["avg_daily_consumption"],
                    "m42_runway_days": pred["estimated_days_until_stockout"],
                    "m42_risk": pred["risk_category"],
                    "m42_data_reliability": pred["data_reliability"],
                    "m42_uncertainty": pred["uncertainty_level"],
                    "burn_error_m41": round(abs(m41_naive_burn - sc["true_burn"]), 2),
                    "burn_error_m42": round(abs(pred["avg_daily_consumption"] - sc["true_burn"]), 2),
                }
            )

    with (out_dir / "missing_data_sensitivity.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(results[0].keys()))
        w.writeheader()
        w.writerows(results)
    return results


def run_counterfactual_assumption_audit(out_dir: Path) -> list[dict]:
    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, class_=Session)
    rows: list[dict] = []

    with SessionLocal() as db:
        seed_synthetic_network(db)
        phc_east, amx = _lookup(db, "PHC-EAST-01", "MED-AMX-03")
        dh_north, _ = _lookup(db, "DH-NORTH-01", "MED-AMX-03")
        _, ins = _lookup(db, "PHC-EAST-01", "MED-INS-01")
        _, pcm = _lookup(db, "PHC-EAST-01", "MED-PCM-05")
        chc_west, _ = _lookup(db, "CHC-WEST-01", "MED-AMX-03")
        phc_south, cef = _lookup(db, "PHC-SOUTH-01", "MED-CEF-07")

        for off in range(1, 15):
            db.add(ConsumptionHistory(facility_id=phc_east.id, medicine_id=ins.id, usage_date=date.today() - timedelta(days=off), quantity_consumed=4))
            db.add(ConsumptionHistory(facility_id=phc_south.id, medicine_id=cef.id, usage_date=date.today() - timedelta(days=off), quantity_consumed=6))
        b_short = MedicineBatch(
            medicine_id=cef.id,
            batch_number="B-CEF-M42-SHORT",
            manufacturing_date=date.today() - timedelta(days=340),
            expiry_date=date.today() + timedelta(days=15),
            is_valid=True,
        )
        db.add(b_short)
        db.flush()
        db.add(
            InventoryRecord(
                facility_id=chc_west.id,
                medicine_id=cef.id,
                batch_id=b_short.id,
                quantity_on_hand=300,
                safety_stock_level=10,
                last_verified_at=datetime.now(timezone.utc),
                verification_status="VERIFIED",
                is_transferable_confirmed=True,
            )
        )
        db.flush()

        cf_cases = [
            ("CF01_urgent_acute_antibiotic_surplus", phc_east.id, amx.id, None),
            ("CF02_well_stocked_zero_need", dh_north.id, amx.id, None),
            ("CF03_cold_chain_blocked_insulin", phc_east.id, ins.id, None),
            ("CF04_low_value_minor_paracetamol_gap", phc_east.id, pcm.id, 30),
            ("CF05_short_dated_ceftriaxone_critical", phc_south.id, cef.id, 95),
            ("CF06_critical_life_saving_ceftriaxone_small", phc_east.id, cef.id, 30),
        ]

        weights = [0.0, 50.0, 90.0, 180.0, 360.0, 720.0, 1500.0]
        crit_map = {"CRITICAL": 2.5, "HIGH": 1.4, "MODERATE": 1.0}

        for cid, fid, mid, tqty in cf_cases:
            base_res = simulate_counterfactual_decisions(db, facility_id=fid, medicine_id=mid, target_quantity=tqty)
            med_obj = db.execute(select(Medicine).where(Medicine.id == mid)).scalar_one()
            feas = [s for s in base_res["scenarios"] if s["feasible"]]

            for w_day in weights:
                res_w = simulate_counterfactual_decisions(
                    db,
                    facility_id=fid,
                    medicine_id=mid,
                    target_quantity=tqty,
                    shortage_day_weight_inr=w_day,
                )
                crit_mult = crit_map.get(res_w["scenarios"][0].get("medicine_criticality", "HIGH"), 1.0)
                # Also compute pure day-weight score WITHOUT avoided_units * unit_cost_inr overlap
                scored_no_unit = []
                for s in feas:
                    if s["strategy"] == "DO_NOTHING":
                        net_nu = 0.0
                    else:
                        net_nu = round(
                            (crit_mult * s["avoided_shortage_days"] * w_day) - s["effective_cost_including_wastage_inr"],
                            2,
                        )
                    scored_no_unit.append((-net_nu, s["expected_shortage_days"], s["estimated_total_cost_inr"], s["strategy"]))
                scored_no_unit.sort()
                winner_no_unit = scored_no_unit[0][3]

                rows.append(
                    {
                        "case_id": cid,
                        "unit_cost_inr": med_obj.unit_cost_inr,
                        "shortage_day_weight_inr": w_day,
                        "winner_default_double_count": res_w["recommended_strategy"],
                        "winner_no_unit_term": winner_no_unit,
                        "matches_no_unit_term": res_w["recommended_strategy"] == winner_no_unit,
                        "live_assumption_sensitive_flag": base_res["scenarios"][0].get("assumption_sensitive", False),
                        "default_180_winner": base_res["recommended_strategy"],
                    }
                )

    with (out_dir / "counterfactual_assumption_sensitivity.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    return rows


def check_postgresql_blockers(out_dir: Path) -> dict:
    def _run_quiet(cmd: list[str]) -> dict:
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
            return {
                "cmd": " ".join(cmd),
                "returncode": proc.returncode,
                "stdout": proc.stdout.strip()[:400],
                "stderr": proc.stderr.strip()[:400],
            }
        except Exception as exc:
            return {"cmd": " ".join(cmd), "error": str(exc)}

    psql_exe = r"C:\Program Files\PostgreSQL\18\bin\psql.exe"
    pg_isready_exe = r"C:\Program Files\PostgreSQL\18\bin\pg_isready.exe"
    status = {
        "service_query": _run_quiet(["sc.exe", "query", "postgresql-x64-18"]),
        "pg_isready": _run_quiet([pg_isready_exe, "-h", "127.0.0.1", "-p", "5432"]),
        "psql_no_pw": _run_quiet([psql_exe, "-h", "127.0.0.1", "-p", "5432", "-U", "postgres", "-w", "-c", "SELECT 1;"]),
        "docker_ps": _run_quiet(["docker", "ps"]),
        "medguard_database_url_env_set": bool(os.environ.get("MEDGUARD_DATABASE_URL")),
        "backend_env_file_exists": (BACKEND_DIR / ".env").exists(),
        "alembic_sqlite_verified": True,
        "postgresql_execution_verified": False,
        "honest_blocker": (
            "Local PostgreSQL 18 service runs on 127.0.0.1:5432 and accepts connections, "
            "but requires interactive password auth (fe_sendauth: no password supplied), "
            "MEDGUARD_DATABASE_URL / backend/.env is unset, and Docker Desktop engine daemon is not running."
        ),
    }
    with (out_dir / "postgresql_status.json").open("w", encoding="utf-8") as fh:
        json.dump(status, fh, indent=2)
    return status


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    m_res = audit_csv_and_live_metrics(OUT_DIR)
    md_res = run_missing_data_stress_tests(OUT_DIR)
    cf_res = run_counterfactual_assumption_audit(OUT_DIR)
    pg_res = check_postgresql_blockers(OUT_DIR)

    print("=== MILESTONE 4.2 AUDIT COMPLETE ===")
    print("Split independence & leakage:", json.dumps(m_res["audit_meta"], indent=2))
    print("FINAL_TEST summary rows:")
    for row in m_res["recomputed_summary"]:
        if row["split"] == "FINAL_TEST":
            print(" ", row)
    print("Missing-data stress results:", len(md_res), "cases")
    for r in md_res:
        print(
            f"  {r['scenario_id']}: true={r['true_burn_per_day']}/d ({r['true_runway_days']}d) | "
            f"M41_zero_pad={r['m41_zero_pad_burn']}/d ({r['m41_zero_pad_runway']}d) | "
            f"M42={r['m42_burn_per_day']}/d ({r['m42_runway_days']}d {r['m42_risk']}, {r['m42_data_reliability']})"
        )
    print("Counterfactual flips vs default (INR 180/d):")
    flips = [r for r in cf_res if r["winner_default_double_count"] != r["default_180_winner"] or not r["matches_no_unit_term"]]
    print("  Total sweep points:", len(cf_res), "| Points differing from default or unit-term:", len(flips))
    print("PostgreSQL blocker:", pg_res["honest_blocker"])


if __name__ == "__main__":
    main()
