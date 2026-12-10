"""Evaluate Baseline (Milestone 4) vs Improved (Milestone 4.1) Stockout Intelligence
across DEV (24), CALIBRATION (30), and UNTOUCHED FINAL_TEST (40) splits.
"""

from dataclasses import asdict
from datetime import timedelta
import csv
import json
import math
from pathlib import Path
import statistics
import sys

ROOT_DIR = Path(__file__).resolve().parents[3]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from sqlalchemy.orm import Session, sessionmaker

from app.core.database import build_engine
from app.models import Base
from app.models.facility import HealthcareFacility, Supplier
from app.models.inventory import ConsumptionHistory, InventoryRecord
from app.models.medicine import Medicine, MedicineBatch
from app.models.operations import ProcurementOrder, TransferRequest
from app.services.stockout_service import _simulate_days_until_stockout, predict_facility_medicine_stockout
from scenarios_m41 import (
    M41ScenarioSpec,
    PREDICTION_DATE,
    PREDICTION_DT,
    build_all_splits,
    simulate_ground_truth,
)


def run_frozen_baseline_prediction(spec: M41ScenarioSpec) -> dict:
    """Exact frozen Milestone 4 baseline stockout algorithm (no zero-padding, unweighted 30d mean,
    no supplier reliability escalation, no lead-time buffer, no INSUFFICIENT_DATA tier)."""
    rows = [q for _d, q in sorted(spec.history_series_past_30d, key=lambda x: -x[0])]
    if not rows:
        mean_val = 0.0
        std_val = 0.0
        cv_val = 0.0
    else:
        mean_val = round(sum(rows) / len(rows), 2)
        std_val = round(statistics.stdev(rows) if len(rows) >= 2 else 0.0, 2)
        cv_val = round((std_val / mean_val) if mean_val > 0 else 0.0, 3)

    lead = spec.configured_lead_time_days
    arrivals: dict[int, int] = {}
    inc_within_lead = 0
    for off, qty, _kind in spec.scheduled_incoming_known_at_t0:
        arrivals[off] = arrivals.get(off, 0) + qty
        if off <= lead:
            inc_within_lead += qty

    stat_safety = int(math.ceil(1.65 * std_val * math.sqrt(lead)))
    eff_safety = max(spec.safety_stock_level, stat_safety)
    days_out = _simulate_days_until_stockout(
        starting_stock=spec.initial_confirmed_stock,
        daily_demand=mean_val,
        arrivals_by_day=arrivals,
    )

    if mean_val <= 0:
        risk = "HIGH" if spec.initial_confirmed_stock == 0 else "LOW"
    else:
        assert days_out is not None
        if spec.initial_confirmed_stock == 0 or days_out <= 3.0 or (
            spec.safety_stock_level > 0 and spec.initial_confirmed_stock < spec.safety_stock_level * 0.5 and inc_within_lead == 0
        ):
            risk = "CRITICAL"
        elif days_out <= float(lead) or spec.initial_confirmed_stock <= eff_safety:
            risk = "HIGH"
        elif days_out <= float(lead * 2) or spec.initial_confirmed_stock <= int(math.ceil(mean_val * lead + eff_safety)):
            risk = "MODERATE"
        else:
            risk = "LOW"

    return {
        "avg_daily_consumption": mean_val,
        "estimated_days_until_stockout": days_out,
        "risk_category": risk,
    }


def _aggregate_metrics(rows: list[dict], prefix: str) -> dict:
    errs = [r[f"{prefix}_abs_error"] for r in rows if r[f"{prefix}_abs_error"] is not None]
    mae = round(sum(errs) / len(errs), 2) if errs else 0.0
    rmse = round(math.sqrt(sum(e * e for e in errs) / len(errs)), 2) if errs else 0.0
    tp = sum(1 for r in rows if r[f"{prefix}_outcome"] == "TP")
    fp = sum(1 for r in rows if r[f"{prefix}_outcome"] == "FP")
    fn = sum(1 for r in rows if r[f"{prefix}_outcome"] == "FN")
    tn = sum(1 for r in rows if r[f"{prefix}_outcome"] == "TN")
    prec = round(tp / (tp + fp), 3) if (tp + fp) else 0.0
    rec = round(tp / (tp + fn), 3) if (tp + fn) else 0.0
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
        "f1": f1,
    }


def run_evaluation(out_dir: Path) -> dict:
    splits = build_all_splits()
    all_specs = [sp for split_list in splits.values() for sp in split_list]

    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, class_=Session)

    scenario_rows: list[dict] = []
    for idx, spec in enumerate(all_specs, start=1):
        base_pred = run_frozen_baseline_prediction(spec)

        with SessionLocal() as db:
            sup = Supplier(
                supplier_code=f"SUP-E-{idx}",
                name=f"Eval Supplier {idx} [SYNTHETIC]",
                average_lead_time_days=spec.configured_lead_time_days,
                reliability_score=spec.supplier_reliability_score,
                supports_cold_chain=True,
                is_active=True,
            )
            fac = HealthcareFacility(
                facility_code=f"FAC-E-{idx:03d}",
                name=f"Eval Clinic {idx} [SYNTHETIC]",
                facility_type="PHC",
                district="Eval",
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
                facility_code=f"HUB-E-{idx:03d}",
                name=f"Eval Hub {idx} [SYNTHETIC]",
                facility_type="WAREHOUSE",
                district="Eval",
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
                medicine_code=f"MED-E-{idx:03d}",
                name=f"Eval Med {idx}",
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
                batch_number=f"B-E-V-{idx}",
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
                    batch_number=f"B-E-Q-{idx}",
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

            for days_ago, qty in spec.history_series_past_30d:
                db.add(
                    ConsumptionHistory(
                        facility_id=fac.id,
                        medicine_id=med.id,
                        usage_date=PREDICTION_DATE - timedelta(days=days_ago),
                        quantity_consumed=qty,
                        is_synthetic_demo=True,
                    )
                )

            for o_idx, (exp_off, qty, kind) in enumerate(spec.scheduled_incoming_known_at_t0, start=1):
                if kind == "PO":
                    db.add(
                        ProcurementOrder(
                            order_code=f"PO-E-{idx}-{o_idx}",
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
                            request_code=f"TR-E-{idx}-{o_idx}",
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
            imp_pred = predict_facility_medicine_stockout(db, facility=fac, medicine=med, reference_now=PREDICTION_DT)
            db.rollback()

        actual_days, actual_unmet, actual_urgent = simulate_ground_truth(spec)

        def _clf(risk: str) -> str:
            alert = risk in ("CRITICAL", "HIGH")
            if alert and actual_urgent:
                return "TP"
            if alert and not actual_urgent:
                return "FP"
            if not alert and actual_urgent:
                return "FN"
            return "TN"

        b_days = base_pred["estimated_days_until_stockout"]
        i_days = imp_pred["estimated_days_until_stockout"]
        b_err = round(abs(b_days - actual_days), 2) if (b_days is not None and actual_days is not None) else None
        i_err = round(abs(i_days - actual_days), 2) if (i_days is not None and actual_days is not None and imp_pred["risk_category"] != "INSUFFICIENT_DATA") else None

        scenario_rows.append(
            {
                "split": spec.split,
                "scenario_id": spec.scenario_id,
                "category": spec.category,
                "actual_days": actual_days,
                "actual_urgent": actual_urgent,
                "baseline_avg_daily": base_pred["avg_daily_consumption"],
                "baseline_days": b_days,
                "baseline_risk": base_pred["risk_category"],
                "baseline_abs_error": b_err,
                "baseline_outcome": _clf(base_pred["risk_category"]),
                "improved_avg_daily": imp_pred["avg_daily_consumption"],
                "improved_days": i_days,
                "improved_risk": imp_pred["risk_category"],
                "improved_uncertainty": imp_pred["uncertainty_level"],
                "improved_data_reliability": imp_pred["data_reliability"],
                "improved_abs_error": i_err,
                "improved_outcome": _clf(imp_pred["risk_category"]),
            }
        )
    engine.dispose()

    # Summary CSV comparing Baseline vs Improved across splits and by category on FINAL_TEST
    summary_rows: list[dict] = []
    for sp_name in ("DEV", "CALIBRATION", "FINAL_TEST"):
        sub = [r for r in scenario_rows if r["split"] == sp_name]
        for model_name, prefix in (("BASELINE_M4", "baseline"), ("IMPROVED_M41", "improved")):
            m = _aggregate_metrics(sub, prefix)
            summary_rows.append({"scope": f"SPLIT:{sp_name}", "model": model_name, **m})

    final_rows = [r for r in scenario_rows if r["split"] == "FINAL_TEST"]
    cats = sorted({r["category"] for r in final_rows})
    for cat in cats:
        sub = [r for r in final_rows if r["category"] == cat]
        for model_name, prefix in (("BASELINE_M4", "baseline"), ("IMPROVED_M41", "improved")):
            m = _aggregate_metrics(sub, prefix)
            summary_rows.append({"scope": f"FINAL_TEST:{cat}", "model": model_name, **m})

    # Write CSVs
    with (out_dir / "stockout_baseline_vs_improved.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(summary_rows[0].keys()))
        w.writeheader()
        w.writerows(summary_rows)

    with (out_dir / "stockout_scenario_metrics.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(scenario_rows[0].keys()))
        w.writeheader()
        w.writerows(scenario_rows)

    defs_payload = {
        "generated_for": "MEDGUARD Milestone 4.1 3-Split Benchmark (100% synthetic data)",
        "prediction_reference_date": str(PREDICTION_DATE),
        "horizon_days": 60,
        "frozen_m41_parameters": {
            "min_reliable_observed_days": 3,
            "recent_shift_blend": 0.70,
            "lead_time_alert_buffer_days": 2.0,
            "supplier_reliability_fragility_threshold": 0.88,
        },
        "summary_comparison": summary_rows[:6],
        "scenarios": {k: [asdict(s) for s in v] for k, v in splits.items()},
    }
    (out_dir / "scenario_definitions.json").write_text(json.dumps(defs_payload, indent=2), encoding="utf-8")
    return {"summary_rows": summary_rows, "scenario_rows": scenario_rows}


if __name__ == "__main__":
    bm41 = Path(__file__).resolve().parents[1]
    res = run_evaluation(bm41)
    print(json.dumps(res["summary_rows"][:6], indent=2))
