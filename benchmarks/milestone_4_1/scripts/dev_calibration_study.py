"""Run Baseline Stockout Prediction strictly on DEV and CALIBRATION splits (never touches FINAL_TEST)."""

from datetime import timedelta
import json
import math
from pathlib import Path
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
from app.services.stockout_service import predict_facility_medicine_stockout
from scenarios_m41 import (
    M41ScenarioSpec,
    PREDICTION_DATE,
    PREDICTION_DT,
    build_all_splits,
    simulate_ground_truth,
)


def evaluate_current_service_on_split(scenarios: list[M41ScenarioSpec]) -> tuple[dict, list[dict]]:
    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, class_=Session)
    rows = []

    for idx, spec in enumerate(scenarios, start=1):
        with SessionLocal() as db:
            sup = Supplier(
                supplier_code=f"SUP-D-{idx}",
                name=f"Supplier {idx} [SYNTHETIC]",
                average_lead_time_days=spec.configured_lead_time_days,
                reliability_score=spec.supplier_reliability_score,
                supports_cold_chain=True,
                is_active=True,
            )
            fac = HealthcareFacility(
                facility_code=f"FAC-D-{idx:03d}",
                name=f"Clinic {idx} [SYNTHETIC]",
                facility_type="PHC",
                district="Benchmark",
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
                facility_code=f"HUB-D-{idx:03d}",
                name=f"Hub {idx} [SYNTHETIC]",
                facility_type="WAREHOUSE",
                district="Benchmark",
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
                medicine_code=f"MED-D-{idx:03d}",
                name=f"Medicine {idx}",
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
                batch_number=f"B-D-V-{idx}",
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
                    batch_number=f"B-D-Q-{idx}",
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
                            order_code=f"PO-D-{idx}-{o_idx}",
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
                            request_code=f"TR-D-{idx}-{o_idx}",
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
            pred = predict_facility_medicine_stockout(db, facility=fac, medicine=med, reference_now=PREDICTION_DT)
            db.rollback()

        actual_days, actual_unmet, actual_urgent = simulate_ground_truth(spec)
        pred_days = pred["estimated_days_until_stockout"]
        pred_alert = pred["risk_category"] in ("CRITICAL", "HIGH")
        abs_err = round(abs(pred_days - actual_days), 2) if (pred_days is not None and actual_days is not None) else None
        rows.append(
            {
                "scenario_id": spec.scenario_id,
                "category": spec.category,
                "pred_risk": pred["risk_category"],
                "pred_avg": pred["avg_daily_consumption"],
                "pred_days": pred_days,
                "actual_days": actual_days,
                "abs_err": abs_err,
                "pred_alert": pred_alert,
                "actual_urgent": actual_urgent,
                "outcome": (
                    "TP" if pred_alert and actual_urgent else
                    "FP" if pred_alert and not actual_urgent else
                    "FN" if not pred_alert and actual_urgent else
                    "TN"
                ),
            }
        )
    engine.dispose()

    errs = [r["abs_err"] for r in rows if r["abs_err"] is not None]
    mae = round(sum(errs) / len(errs), 2) if errs else 0.0
    rmse = round(math.sqrt(sum(e * e for e in errs) / len(errs)), 2) if errs else 0.0
    tp = sum(1 for r in rows if r["outcome"] == "TP")
    fp = sum(1 for r in rows if r["outcome"] == "FP")
    fn = sum(1 for r in rows if r["outcome"] == "FN")
    tn = sum(1 for r in rows if r["outcome"] == "TN")
    prec = round(tp / (tp + fp), 3) if (tp + fp) else 0.0
    rec = round(tp / (tp + fn), 3) if (tp + fn) else 0.0
    f1 = round(2 * prec * rec / (prec + rec), 3) if (prec + rec) else 0.0
    return {"mae": mae, "rmse": rmse, "tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": prec, "recall": rec, "f1": f1}, rows


if __name__ == "__main__":
    splits = build_all_splits()
    for split_name in ("DEV", "CALIBRATION"):
        metrics, detail = evaluate_current_service_on_split(splits[split_name])
        print(f"=== BASELINE {split_name} ===")
        print(json.dumps(metrics, indent=2))
        for r in detail:
            if r["outcome"] in ("FN", "FP") or (r["abs_err"] is not None and r["abs_err"] >= 3.0):
                print(" ", r)
