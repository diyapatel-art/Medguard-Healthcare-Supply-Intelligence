"""Evaluate Part 3 (Unseen Stress Tests), Part 4 (Metamorphic Invariants),
and Part 5 (Counterfactual Stress Sweep).

Outputs under benchmarks/milestone_4_3/:
- stress_test_results.csv
- metamophic summary & metamorphic_test_results.csv
- counterfactual_stress_results.csv
"""

import csv
from datetime import date, datetime, timedelta, timezone
import math
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parents[3]
BACKEND_DIR = ROOT_DIR / "backend"
M41_SCRIPTS = ROOT_DIR / "benchmarks" / "milestone_4_1" / "scripts"
M43_SCRIPTS = Path(__file__).resolve().parent

for p in (BACKEND_DIR, M41_SCRIPTS, M43_SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.core.database import build_engine  # noqa: E402
from app.models import Base  # noqa: E402
from app.models.facility import HealthcareFacility, Supplier  # noqa: E402
from app.models.inventory import ConsumptionHistory, InventoryRecord  # noqa: E402
from app.models.medicine import Medicine, MedicineBatch  # noqa: E402
from app.models.operations import ProcurementOrder  # noqa: E402
from app.services.counterfactual_service import simulate_counterfactual_decisions  # noqa: E402
from app.services.seed_service import seed_synthetic_network  # noqa: E402
from app.services.stockout_service import predict_facility_medicine_stockout  # noqa: E402
from app.services.truth_engine import get_confirmed_transferable_stock  # noqa: E402
from evaluate_m41_counterfactuals import _lookup  # noqa: E402
from evaluate_m43_factorial_ablation import _agg, _clf, _eval_one_spec  # noqa: E402
from scenarios_m41 import PREDICTION_DATE, PREDICTION_DT, simulate_ground_truth  # noqa: E402
from scenarios_m43 import M43StressSpec, build_unseen_stress_scenarios  # noqa: E402

RISK_RANK = {"LOW": 0, "MODERATE": 1, "HIGH": 2, "CRITICAL": 3}


def run_stress_suite(out_dir: Path, SessionLocal) -> dict:
    specs: list[M43StressSpec] = build_unseen_stress_scenarios()
    rows: list[dict] = []

    for idx, st in enumerate(specs, start=1):
        with SessionLocal() as db:
            sup = Supplier(
                supplier_code=f"SUP-S-{idx}",
                name=f"Stress Supplier {idx} [SYNTHETIC]",
                average_lead_time_days=st.spec.configured_lead_time_days,
                reliability_score=st.spec.supplier_reliability_score,
                supports_cold_chain=True,
                is_active=True,
            )
            fac = HealthcareFacility(
                facility_code=f"FAC-S-{idx:03d}",
                name=f"Stress Clinic {idx} [SYNTHETIC]",
                facility_type="PHC",
                district="Stress",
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
                medicine_code=f"MED-S-{idx:03d}",
                name=f"Stress Med {idx}",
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

            b_val = MedicineBatch(
                medicine_id=med.id,
                supplier_id=sup.id,
                batch_number=f"B-S-V-{idx}",
                manufacturing_date=PREDICTION_DATE - timedelta(days=90),
                expiry_date=PREDICTION_DATE + timedelta(days=240),
                is_valid=True,
            )
            db.add(b_val)
            db.flush()

            if st.verification_age_days >= 30:
                # For 35d stale stress test, put excluded_unverified_stock onto the stale record itself
                db.add(
                    InventoryRecord(
                        facility_id=fac.id,
                        medicine_id=med.id,
                        batch_id=b_val.id,
                        quantity_on_hand=st.spec.excluded_unverified_stock,
                        reserved_quantity=0,
                        quarantined_quantity=0,
                        safety_stock_level=st.spec.safety_stock_level,
                        last_verified_at=PREDICTION_DT - timedelta(days=st.verification_age_days),
                        verification_status="VERIFIED",
                        is_transferable_confirmed=True,
                    )
                )
            else:
                db.add(
                    InventoryRecord(
                        facility_id=fac.id,
                        medicine_id=med.id,
                        batch_id=b_val.id,
                        quantity_on_hand=st.spec.initial_confirmed_stock,
                        reserved_quantity=0,
                        quarantined_quantity=0,
                        safety_stock_level=st.spec.safety_stock_level,
                        last_verified_at=PREDICTION_DT - timedelta(days=st.verification_age_days),
                        verification_status="VERIFIED",
                        is_transferable_confirmed=True,
                    )
                )
                if st.spec.excluded_unverified_stock > 0:
                    b_bad = MedicineBatch(
                        medicine_id=med.id,
                        supplier_id=sup.id,
                        batch_number=f"B-S-BAD-{idx}",
                        manufacturing_date=PREDICTION_DATE - timedelta(days=10),
                        expiry_date=PREDICTION_DATE - timedelta(days=20) if st.has_invalid_batch else PREDICTION_DATE + timedelta(days=200),
                        is_valid=not st.has_invalid_batch,
                    )
                    db.add(b_bad)
                    db.flush()
                    db.add(
                        InventoryRecord(
                            facility_id=fac.id,
                            medicine_id=med.id,
                            batch_id=b_bad.id,
                            quantity_on_hand=st.spec.excluded_unverified_stock,
                            reserved_quantity=0,
                            quarantined_quantity=st.spec.excluded_unverified_stock,
                            safety_stock_level=0,
                            last_verified_at=PREDICTION_DT - timedelta(days=1),
                            verification_status="INVALID" if st.has_invalid_batch else "QUARANTINED",
                            is_transferable_confirmed=False,
                        )
                    )

            for d_off, qty in st.spec.history_series_past_30d:
                db.add(
                    ConsumptionHistory(
                        facility_id=fac.id,
                        medicine_id=med.id,
                        usage_date=PREDICTION_DATE - timedelta(days=d_off),
                        quantity_consumed=qty,
                        is_synthetic_demo=True,
                    )
                )
            for o_idx, (exp_off, qty, _kind) in enumerate(st.spec.scheduled_incoming_known_at_t0, start=1):
                db.add(
                    ProcurementOrder(
                        order_code=f"PO-S-{idx}-{o_idx}",
                        facility_id=fac.id,
                        medicine_id=med.id,
                        supplier_id=sup.id,
                        quantity_ordered=qty,
                        estimated_cost_inr=qty * 12.0,
                        expected_delivery_at=PREDICTION_DT + timedelta(days=exp_off),
                        status="ORDERED",
                    )
                )
            db.flush()
            pred = predict_facility_medicine_stockout(db, facility=fac, medicine=med, reference_now=PREDICTION_DT)
            db.rollback()

        act_d, _u, act_urg = simulate_ground_truth(st.spec)
        pred_d = pred["estimated_days_until_stockout"]
        err = (
            round(abs(pred_d - act_d), 2)
            if (act_d is not None and pred_d is not None and pred["risk_category"] != "INSUFFICIENT_DATA")
            else None
        )
        outcome = _clf(act_urg, pred["risk_category"])
        rows.append(
            {
                "seed": st.seed,
                "scenario_id": st.scenario_id,
                "stress_type": st.stress_type,
                "description": st.description,
                "confirmed_stock": pred["confirmed_available_quantity"],
                "excluded_stock": pred["excluded_unverified_quantity"],
                "actual_days": act_d,
                "actual_urgent": act_urg,
                "pred_days": pred_d,
                "pred_avg_daily": pred["avg_daily_consumption"],
                "risk_category": pred["risk_category"],
                "data_reliability": pred["data_reliability"],
                "uncertainty_level": pred["uncertainty_level"],
                "abs_error": err,
                "outcome": outcome,
            }
        )

    with (out_dir / "stress_test_results.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    return {"rows": rows, "summary": _agg(rows)}


def run_metamorphic_suite(out_dir: Path, SessionLocal) -> dict:
    """Execute 7 strict metamorphic properties + 1 documented piecewise-threshold check across seeded network."""
    results: list[dict] = []

    def _record(prop_id: str, case_id: str, relation: str, before_val: str, after_val: str, passed: bool, note: str = "") -> None:
        results.append(
            {
                "property_id": prop_id,
                "case_id": case_id,
                "metamorphic_relation": relation,
                "before_state": before_val,
                "after_state": after_val,
                "passed": passed,
                "note": note,
            }
        )

    with SessionLocal() as db:
        seed_synthetic_network(db)
        facilities = db.execute(select(HealthcareFacility).order_by(HealthcareFacility.id)).scalars().all()
        medicines = db.execute(select(Medicine).order_by(Medicine.id)).scalars().all()
        now = datetime.now(timezone.utc)

        # Pick 15 diverse facility-medicine pairs with positive demand & stock for MR1, MR2, MR4, MR5
        pairs: list[tuple[HealthcareFacility, Medicine]] = []
        for f in facilities:
            for m in medicines:
                p = predict_facility_medicine_stockout(db, facility=f, medicine=m, reference_now=now)
                if (
                    p["avg_daily_consumption"] > 0
                    and p["confirmed_available_quantity"] > 0
                    and p["risk_category"] != "INSUFFICIENT_DATA"
                ):
                    pairs.append((f, m))
                if len(pairs) >= 15:
                    break
            if len(pairs) >= 15:
                break

        # MR1: Increasing confirmed stock must NOT shorten runway or increase risk
        for f, m in pairs:
            cid = f"{f.facility_code}:{m.medicine_code}"
            p0 = predict_facility_medicine_stockout(db, facility=f, medicine=m, reference_now=now)
            rec = db.execute(
                select(InventoryRecord).where(
                    InventoryRecord.facility_id == f.id,
                    InventoryRecord.medicine_id == m.id,
                    InventoryRecord.verification_status == "VERIFIED",
                )
            ).scalars().first()
            if rec is None:
                continue
            orig_qty = rec.quantity_on_hand
            rec.quantity_on_hand = orig_qty + 80
            db.flush()
            p1 = predict_facility_medicine_stockout(db, facility=f, medicine=m, reference_now=now)
            rec.quantity_on_hand = orig_qty
            db.flush()
            d0, d1 = p0["estimated_days_until_stockout"], p1["estimated_days_until_stockout"]
            r0, r1 = RISK_RANK.get(p0["risk_category"], -1), RISK_RANK.get(p1["risk_category"], -1)
            ok = (d1 is not None and d0 is not None and d1 >= d0) and (r1 <= r0)
            _record(
                "MR1_STOCK_UP",
                cid,
                "confirmed_stock(+80) => runway >= before AND risk <= before",
                f"{d0}d/{p0['risk_category']}",
                f"{d1}d/{p1['risk_category']}",
                ok,
            )

        # MR2: Increasing demand multiplier (1.0 -> 1.6) must NOT lengthen runway or decrease risk
        for f, m in pairs:
            cid = f"{f.facility_code}:{m.medicine_code}"
            p0 = predict_facility_medicine_stockout(db, facility=f, medicine=m, reference_now=now, demand_multiplier=1.0)
            p1 = predict_facility_medicine_stockout(db, facility=f, medicine=m, reference_now=now, demand_multiplier=1.6)
            d0, d1 = p0["estimated_days_until_stockout"], p1["estimated_days_until_stockout"]
            r0, r1 = RISK_RANK.get(p0["risk_category"], -1), RISK_RANK.get(p1["risk_category"], -1)
            ok = (d1 is not None and d0 is not None and d1 <= d0) and (r1 >= r0)
            _record(
                "MR2_DEMAND_UP",
                cid,
                "demand(1.6x) => runway <= before AND risk >= before",
                f"{d0}d/{p0['risk_category']}",
                f"{d1}d/{p1['risk_category']}",
                ok,
            )

        # MR3: Delaying incoming PO by +5 days must NOT lengthen runway or reduce risk
        sup_default = db.execute(select(Supplier).order_by(Supplier.id)).scalars().first()
        po_targets = list(db.execute(select(ProcurementOrder).where(ProcurementOrder.status.in_(["ORDERED", "IN_TRANSIT"]))).scalars().all())
        temp_pos: list[ProcurementOrder] = []
        if len(po_targets) < 10 and sup_default is not None:
            for p_idx, (f, m) in enumerate(pairs[:10], start=1):
                temp_po = ProcurementOrder(
                    order_code=f"PO-MM-{p_idx:03d}",
                    facility_id=f.id,
                    medicine_id=m.id,
                    supplier_id=sup_default.id,
                    quantity_ordered=250,
                    estimated_cost_inr=2500.0,
                    expected_delivery_at=now + timedelta(days=2),
                    status="ORDERED",
                )
                db.add(temp_po)
                temp_pos.append(temp_po)
            db.flush()
            po_targets.extend(temp_pos)

        for po in po_targets[:10]:
            f = db.execute(select(HealthcareFacility).where(HealthcareFacility.id == po.facility_id)).scalar_one()
            m = db.execute(select(Medicine).where(Medicine.id == po.medicine_id)).scalar_one()
            cid = f"{f.facility_code}:{m.medicine_code}:{po.order_code}"
            p0 = predict_facility_medicine_stockout(db, facility=f, medicine=m, reference_now=now)
            orig_exp = po.expected_delivery_at
            po.expected_delivery_at = orig_exp + timedelta(days=5)
            db.flush()
            p1 = predict_facility_medicine_stockout(db, facility=f, medicine=m, reference_now=now)
            po.expected_delivery_at = orig_exp
            db.flush()
            d0, d1 = p0["estimated_days_until_stockout"], p1["estimated_days_until_stockout"]
            r0, r1 = RISK_RANK.get(p0["risk_category"], -1), RISK_RANK.get(p1["risk_category"], -1)
            ok = ((d0 is None and d1 is None) or (d0 is not None and d1 is not None and d1 <= d0)) and (r1 >= r0)
            _record(
                "MR3_DELAY_PO",
                cid,
                "PO expected_delivery(+5d) => runway <= before AND risk >= before",
                f"{d0}d/{p0['risk_category']}",
                f"{d1}d/{p1['risk_category']}",
                ok,
            )
        for temp_po in temp_pos:
            db.delete(temp_po)
        db.flush()

        # MR8: Documented piecewise nonlinear exception around CV=0.35 & recent_7d shift >=1.25x
        phc_check, med_check = pairs[1] if len(pairs) > 1 else pairs[0]
        base_h = db.execute(
            select(ConsumptionHistory).where(
                ConsumptionHistory.facility_id == phc_check.id,
                ConsumptionHistory.medicine_id == med_check.id,
            )
        ).scalars().all()
        p_low_cv = predict_facility_medicine_stockout(db, facility=phc_check, medicine=med_check, reference_now=now)
        orig_rec_check = db.execute(
            select(InventoryRecord).where(
                InventoryRecord.facility_id == phc_check.id,
                InventoryRecord.medicine_id == med_check.id,
            )
        ).scalars().first()
        if orig_rec_check is not None and len(base_h) >= 4:
            # Perturb variance smoothly across CV=0.35 without changing total 30d consumption
            q_saved = [(h, h.quantity_consumed) for h in base_h]
            mean_q = sum(q for _, q in q_saved) / len(q_saved)
            for idx_h, (h_obj, _oldq) in enumerate(q_saved):
                h_obj.quantity_consumed = int(max(1, round(mean_q * (1.7 if idx_h % 2 == 0 else 0.3))))
            db.flush()
            p_hi_cv = predict_facility_medicine_stockout(db, facility=phc_check, medicine=med_check, reference_now=now)
            for h_obj, oldq in q_saved:
                h_obj.quantity_consumed = oldq
            db.flush()
            _record(
                "MR8_NONLINEAR_CV_THRESHOLD_DOC",
                f"{phc_check.facility_code}:{med_check.medicine_code}",
                "Mean-preserving variance bump crossing CV>=0.35 increases effective safety buffer monotonically",
                f"CV={p_low_cv['demand_cv']},buf={p_low_cv['effective_safety_stock']}",
                f"CV={p_hi_cv['demand_cv']},buf={p_hi_cv['effective_safety_stock']}",
                p_hi_cv["effective_safety_stock"] >= p_low_cv["effective_safety_stock"],
                note="Documented expected piecewise threshold expansion (+1.0d HIGH horizon & Z*sigma*sqrt(L) floor)",
            )

        # MR4: Marking inventory stale (35d ago) must NOT increase confirmed transferable stock
        for f, m in pairs:
            cid = f"{f.facility_code}:{m.medicine_code}"
            before_s = get_confirmed_transferable_stock(db, f.id, m.id, reference_now=now)["confirmed_transferable_quantity"]
            recs = db.execute(
                select(InventoryRecord).where(InventoryRecord.facility_id == f.id, InventoryRecord.medicine_id == m.id)
            ).scalars().all()
            orig_dates = [r.last_verified_at for r in recs]
            for r in recs:
                r.last_verified_at = now - timedelta(days=35)
            db.flush()
            after_s = get_confirmed_transferable_stock(db, f.id, m.id, reference_now=now)["confirmed_transferable_quantity"]
            for r, od in zip(recs, orig_dates):
                r.last_verified_at = od
            db.flush()
            _record(
                "MR4_STALE_NEVER_INCREASES",
                cid,
                "last_verified_at(-35d) => confirmed_transferable == 0 <= before",
                str(before_s),
                str(after_s),
                after_s <= before_s and after_s == 0,
            )

        # MR5: Removing reliable history (<3 days) must NOT raise confidence or classify LOW
        for f, m in pairs[:10]:
            cid = f"{f.facility_code}:{m.medicine_code}"
            p0 = predict_facility_medicine_stockout(db, facility=f, medicine=m, reference_now=now)
            ch_rows = db.execute(
                select(ConsumptionHistory)
                .where(ConsumptionHistory.facility_id == f.id, ConsumptionHistory.medicine_id == m.id)
                .order_by(ConsumptionHistory.usage_date.desc())
            ).scalars().all()
            saved = [(c.usage_date, c.quantity_consumed) for c in ch_rows]
            for c in ch_rows[2:]:
                db.delete(c)
            db.flush()
            p1 = predict_facility_medicine_stockout(db, facility=f, medicine=m, reference_now=now)
            # Restore via rollback-safe reinsert
            for c in ch_rows[2:]:
                db.add(ConsumptionHistory(facility_id=f.id, medicine_id=m.id, usage_date=c.usage_date, quantity_consumed=c.quantity_consumed))
            db.flush()
            ok = (p1["risk_category"] in {"INSUFFICIENT_DATA", "CRITICAL"}) and (p1["uncertainty_level"] == "HIGH")
            _record(
                "MR5_REMOVE_HISTORY",
                cid,
                "history(<3d) => risk in {INSUFFICIENT_DATA, CRITICAL} AND uncertainty == HIGH",
                f"{p0['risk_category']}/{p0['uncertainty_level']}",
                f"{p1['risk_category']}/{p1['uncertainty_level']}",
                ok,
            )

        # MR6 & MR7: Counterfactual cost monotonicity & Stage-1 feasibility invariance under huge weight
        phc_east, amx = _lookup(db, "PHC-EAST-01", "MED-AMX-03")
        _, pcm = _lookup(db, "PHC-EAST-01", "MED-PCM-05")
        _, ins = _lookup(db, "PHC-EAST-01", "MED-INS-01")
        dh_north, _ = _lookup(db, "DH-NORTH-01", "MED-AMX-03")
        for f_obj, m_obj, tq, cid in [
            (phc_east, amx, None, "PHC-EAST:AMX"),
            (phc_east, pcm, 30, "PHC-EAST:PCM"),
            (phc_east, ins, None, "PHC-EAST:INS"),
            (dh_north, amx, None, "DH-NORTH:AMX"),
        ]:
            c_low = simulate_counterfactual_decisions(db, facility_id=f_obj.id, medicine_id=m_obj.id, target_quantity=tq, transfer_cost_multiplier=1.0)
            c_hi = simulate_counterfactual_decisions(db, facility_id=f_obj.id, medicine_id=m_obj.id, target_quantity=tq, transfer_cost_multiplier=3.0)
            s_low = next(s for s in c_low["scenarios"] if s["strategy"] == "REDISTRIBUTE")
            s_hi = next(s for s in c_hi["scenarios"] if s["strategy"] == "REDISTRIBUTE")
            if s_low["feasible"] and s_hi["feasible"]:
                ok6 = s_hi["net_benefit_reference_inr"] <= s_low["net_benefit_reference_inr"] and s_hi["estimated_total_cost_inr"] >= s_low["estimated_total_cost_inr"]
            else:
                ok6 = s_low["feasible"] == s_hi["feasible"]
            _record(
                "MR6_COST_MONOTONICITY",
                cid,
                "transfer_cost(3x) => REDISTRIBUTE net_ref <= before",
                f"net={s_low['net_benefit_reference_inr']},feas={s_low['feasible']}",
                f"net={s_hi['net_benefit_reference_inr']},feas={s_hi['feasible']}",
                ok6,
            )

            c_w_huge = simulate_counterfactual_decisions(db, facility_id=f_obj.id, medicine_id=m_obj.id, target_quantity=tq, shortage_day_weight_inr=100000.0)
            feas_before = {s["strategy"]: s["feasible"] for s in c_low["scenarios"]}
            feas_after = {s["strategy"]: s["feasible"] for s in c_w_huge["scenarios"]}
            _record(
                "MR7_FEASIBILITY_WEIGHT_INVARIANCE",
                cid,
                "W_day(100000) NEVER flips Stage-1 infeasible -> feasible",
                str(feas_before),
                str(feas_after),
                feas_before == feas_after,
            )

    with (out_dir / "metamorphic_test_results.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(results[0].keys()))
        w.writeheader()
        w.writerows(results)

    passed = sum(1 for r in results if r["passed"])
    return {"total": len(results), "passed": passed, "failed": len(results) - passed, "rows": results}


def run_counterfactual_stress_suite(out_dir: Path, SessionLocal) -> list[dict]:
    """Stress counterfactual decisions across criticality, transfer cost, lead time, demand surge, no-donor, and safety-stock guard."""
    rows: list[dict] = []
    with SessionLocal() as db:
        seed_synthetic_network(db)
        phc_east, amx = _lookup(db, "PHC-EAST-01", "MED-AMX-03")
        _, ins = _lookup(db, "PHC-EAST-01", "MED-INS-01")
        _, pcm = _lookup(db, "PHC-EAST-01", "MED-PCM-05")
        dh_north, _ = _lookup(db, "DH-NORTH-01", "MED-AMX-03")

        # Seed Insulin consumption on PHC-EAST-01
        for off in range(1, 15):
            db.add(ConsumptionHistory(facility_id=phc_east.id, medicine_id=ins.id, usage_date=date.today() - timedelta(days=off), quantity_consumed=4))
        db.flush()

        def _rec(axis: str, param: str, fac_obj, med_obj, **kwargs) -> None:
            res = simulate_counterfactual_decisions(db, facility_id=fac_obj.id, medicine_id=med_obj.id, **kwargs)
            top = next(s for s in res["scenarios"] if s["strategy"] == res["recommended_strategy"])
            red = next(s for s in res["scenarios"] if s["strategy"] == "REDISTRIBUTE")
            rows.append(
                {
                    "stress_axis": axis,
                    "parameter_value": param,
                    "facility_medicine": f"{fac_obj.facility_code}:{med_obj.medicine_code}",
                    "recommended_strategy": res["recommended_strategy"],
                    "measured_operational_cost_inr": top["estimated_total_cost_inr"],
                    "configured_decision_index_net": top["net_benefit_reference_inr"],
                    "expected_shortage_days": top["expected_shortage_days"],
                    "redistribute_feasible": red["feasible"],
                    "source_risk": top.get("risk_to_supplying_facility"),
                    "assumption_sensitive": top.get("assumption_sensitive", False),
                }
            )

        # Axis 1: Medicine Criticality (Paracetamol 30u marginal dispatch)
        for tier in ("LOW_PRIORITY", "STANDARD_ESSENTIAL", "ESSENTIAL_ACUTE", "CRITICAL_LIFE_SAVING"):
            _rec("criticality_override", tier, phc_east, pcm, target_quantity=30, criticality_override=tier)

        # Axis 2: Transfer cost multiplier (Amoxicillin acute)
        for mult in (0.25, 1.0, 3.0, 8.0, 15.0):
            _rec("transfer_cost_multiplier", f"{mult}x", phc_east, amx, transfer_cost_multiplier=mult)

        # Axis 3: Procurement lead time (Amoxicillin acute)
        for lt in (2, 5, 10, 18):
            _rec("lead_time_override_days", f"{lt}d", phc_east, amx, lead_time_override_days=lt)

        # Axis 4: Shortage duration / demand intensity (Amoxicillin acute)
        for dmult in (0.5, 1.0, 2.0, 3.5):
            _rec("demand_multiplier", f"{dmult}x", phc_east, amx, demand_multiplier=dmult)

        # Axis 5 & 6: Exhaust all donor surplus (protect donor safety stock even under weight = 50,000!)
        amx_recs = db.execute(
            select(InventoryRecord).where(
                InventoryRecord.medicine_id == amx.id,
                InventoryRecord.facility_id != phc_east.id,
            )
        ).scalars().all()
        saved_q = [(r, r.quantity_on_hand) for r in amx_recs]
        for r, _ in saved_q:
            r.quantity_on_hand = r.safety_stock_level  # Strictly protected safety stock only -> 0 surplus!
        db.flush()
        _rec("safety_stock_reserve_block", "surplus=0,W=180", phc_east, amx, shortage_day_weight_inr=180.0)
        _rec("safety_stock_reserve_block", "surplus=0,W=50000", phc_east, amx, shortage_day_weight_inr=50000.0)
        for r, qv in saved_q:
            r.quantity_on_hand = qv
        db.flush()

        # Healthy facility check (must never trigger spend)
        _rec("no_shortage_control", "DH-NORTH-01", dh_north, amx)

    with (out_dir / "counterfactual_stress_results.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    return rows
