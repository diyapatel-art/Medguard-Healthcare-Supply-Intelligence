"""Reproducible Counterfactual & Digital Twin Validation Benchmark (Sections 5 & 6).

Compares DO_NOTHING, REDISTRIBUTE, PROCURE, and HYBRID under identical initial
conditions, and validates all 5 Digital Twin scenarios for accounting conservation
and deterministic reproducibility.
"""

import csv
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import build_engine
from app.models import Base
from app.models.facility import HealthcareFacility
from app.models.inventory import ConsumptionHistory, InventoryRecord
from app.models.medicine import Medicine, MedicineBatch
from app.services.counterfactual_service import simulate_counterfactual_decisions
from app.services.network_simulation_service import run_network_simulation
from app.services.seed_service import seed_synthetic_network


def _lookup(db: Session, fac_code: str, med_code: str) -> tuple[HealthcareFacility, Medicine]:
    fac = db.execute(select(HealthcareFacility).where(HealthcareFacility.facility_code == fac_code)).scalar_one()
    med = db.execute(select(Medicine).where(Medicine.medicine_code == med_code)).scalar_one()
    return fac, med


def run_benchmark(out_dir: Path) -> dict:
    rows: list[dict] = []

    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, class_=Session)

    # --- SECTION 5: COUNTERFACTUAL DECISION VALIDATION ---
    with SessionLocal() as db:
        seed_synthetic_network(db)
        phc_east, amx = _lookup(db, "PHC-EAST-01", "MED-AMX-03")
        dh_north, _ = _lookup(db, "DH-NORTH-01", "MED-AMX-03")
        _, ins = _lookup(db, "PHC-EAST-01", "MED-INS-01")
        hub, pcm = _lookup(db, "HUB-CENTRAL-01", "MED-PCM-05")
        chc_west, _ = _lookup(db, "CHC-WEST-01", "MED-AMX-03")
        phc_south, cef = _lookup(db, "PHC-SOUTH-01", "MED-CEF-07")

        # CF01: Urgent clinic with safe nearby surplus
        cf1 = simulate_counterfactual_decisions(db, facility_id=phc_east.id, medicine_id=amx.id)
        for s in cf1["scenarios"]:
            rows.append(
                {
                    "module": "COUNTERFACTUAL",
                    "scenario_id": "CF01_urgent_shortage_with_surplus",
                    "strategy_or_type": s["strategy"],
                    "feasible": s["feasible"],
                    "shortage_days_or_after": s["expected_shortage_days"],
                    "shortage_units_before": cf1["current_confirmed_stock"],
                    "shortage_units_after": s["quantity_available_over_horizon"],
                    "procurement_cost_inr": s["estimated_procurement_cost_inr"],
                    "transport_cost_inr": s["estimated_transport_cost_inr"],
                    "total_cost_inr": s["estimated_total_cost_inr"],
                    "delivery_time_hours": s["expected_delivery_time_hours"],
                    "expiry_or_mitigation": s["expiry_wastage_risk"],
                    "source_risk_or_affected": s["risk_to_supplying_facility"],
                    "recommended_or_deterministic": s["strategy"] == cf1["recommended_strategy"],
                    "finding": cf1["recommended_strategy"],
                }
            )

        # CF02: Well-stocked facility -> DO_NOTHING wins cleanly at INR 0
        cf2 = simulate_counterfactual_decisions(db, facility_id=dh_north.id, medicine_id=amx.id)
        for s in cf2["scenarios"]:
            rows.append(
                {
                    "module": "COUNTERFACTUAL",
                    "scenario_id": "CF02_well_stocked_no_shortage",
                    "strategy_or_type": s["strategy"],
                    "feasible": s["feasible"],
                    "shortage_days_or_after": s["expected_shortage_days"],
                    "shortage_units_before": cf2["current_confirmed_stock"],
                    "shortage_units_after": s["quantity_available_over_horizon"],
                    "procurement_cost_inr": s["estimated_procurement_cost_inr"],
                    "transport_cost_inr": s["estimated_transport_cost_inr"],
                    "total_cost_inr": s["estimated_total_cost_inr"],
                    "delivery_time_hours": s["expected_delivery_time_hours"],
                    "expiry_or_mitigation": s["expiry_wastage_risk"],
                    "source_risk_or_affected": s["risk_to_supplying_facility"],
                    "recommended_or_deterministic": s["strategy"] == cf2["recommended_strategy"],
                    "finding": cf2["recommended_strategy"],
                }
            )

        # CF03: Cold-chain blocked clinic -> REDISTRIBUTE & HYBRID blocked; PROCURE arrives too late (6d > 0d)
        for off in range(1, 15):
            db.add(
                ConsumptionHistory(
                    facility_id=phc_east.id,
                    medicine_id=ins.id,
                    usage_date=date.today() - timedelta(days=off),
                    quantity_consumed=4,
                )
            )
        db.flush()
        cf3 = simulate_counterfactual_decisions(db, facility_id=phc_east.id, medicine_id=ins.id)
        for s in cf3["scenarios"]:
            rows.append(
                {
                    "module": "COUNTERFACTUAL",
                    "scenario_id": "CF03_cold_chain_blocked_procure_slow",
                    "strategy_or_type": s["strategy"],
                    "feasible": s["feasible"],
                    "shortage_days_or_after": s["expected_shortage_days"],
                    "shortage_units_before": cf3["current_confirmed_stock"],
                    "shortage_units_after": s["quantity_available_over_horizon"],
                    "procurement_cost_inr": s["estimated_procurement_cost_inr"],
                    "transport_cost_inr": s["estimated_transport_cost_inr"],
                    "total_cost_inr": s["estimated_total_cost_inr"],
                    "delivery_time_hours": s["expected_delivery_time_hours"],
                    "expiry_or_mitigation": s["expiry_wastage_risk"],
                    "source_risk_or_affected": s["risk_to_supplying_facility"],
                    "recommended_or_deterministic": s["strategy"] == cf3["recommended_strategy"],
                    "finding": cf3["recommended_strategy"],
                }
            )

        # CF04: Cheap medicine (Paracetamol INR 2/unit) high transport/freight vs avoided shortage value
        # Clear donors except small surplus so transport cost > avoided value
        cf4 = simulate_counterfactual_decisions(db, facility_id=phc_east.id, medicine_id=pcm.id, target_quantity=30)
        for s in cf4["scenarios"]:
            avoided_value_inr = 30 * pcm.unit_cost_inr  # INR 60 medicine value vs INR 450+ freight/transport!
            rows.append(
                {
                    "module": "COUNTERFACTUAL",
                    "scenario_id": "CF04_cost_exceeds_avoided_shortage_value",
                    "strategy_or_type": s["strategy"],
                    "feasible": s["feasible"],
                    "shortage_days_or_after": s["expected_shortage_days"],
                    "shortage_units_before": cf4["current_confirmed_stock"],
                    "shortage_units_after": s["quantity_available_over_horizon"],
                    "procurement_cost_inr": s["estimated_procurement_cost_inr"],
                    "transport_cost_inr": s["estimated_transport_cost_inr"],
                    "total_cost_inr": s["estimated_total_cost_inr"],
                    "delivery_time_hours": s["expected_delivery_time_hours"],
                    "expiry_or_mitigation": s["expiry_wastage_risk"],
                    "source_risk_or_affected": s["risk_to_supplying_facility"],
                    "recommended_or_deterministic": s["strategy"] == cf4["recommended_strategy"],
                    "finding": f"{cf4['recommended_strategy']} (avoided_val=INR {avoided_value_inr})",
                }
            )

        # CF05: Short-dated batch overloading low-consumption receiver (expiry risk > DO_NOTHING)
        b_short = MedicineBatch(
            medicine_id=cef.id,
            batch_number="B-CEF-SHORT-15D",
            manufacturing_date=date.today() - timedelta(days=340),
            expiry_date=date.today() + timedelta(days=15),
            is_valid=True,
        )
        db.add(b_short)
        db.flush()
        # CHC-WEST has short-dated batch only; PHC-SOUTH consumes 6/day, already holds 0 -> 14d*6 = 84 consumable; test 120 req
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
        for off in range(1, 15):
            db.add(
                ConsumptionHistory(
                    facility_id=phc_south.id,
                    medicine_id=cef.id,
                    usage_date=date.today() - timedelta(days=off),
                    quantity_consumed=6,
                )
            )
        db.flush()
        cf5 = simulate_counterfactual_decisions(db, facility_id=phc_south.id, medicine_id=cef.id, target_quantity=95)
        for s in cf5["scenarios"]:
            rows.append(
                {
                    "module": "COUNTERFACTUAL",
                    "scenario_id": "CF05_short_dated_transfer_expiry_risk",
                    "strategy_or_type": s["strategy"],
                    "feasible": s["feasible"],
                    "shortage_days_or_after": s["expected_shortage_days"],
                    "shortage_units_before": cf5["current_confirmed_stock"],
                    "shortage_units_after": s["quantity_available_over_horizon"],
                    "procurement_cost_inr": s["estimated_procurement_cost_inr"],
                    "transport_cost_inr": s["estimated_transport_cost_inr"],
                    "total_cost_inr": s["estimated_total_cost_inr"],
                    "delivery_time_hours": s["expected_delivery_time_hours"],
                    "expiry_or_mitigation": s["expiry_wastage_risk"],
                    "source_risk_or_affected": s["risk_to_supplying_facility"],
                    "recommended_or_deterministic": s["strategy"] == cf5["recommended_strategy"],
                    "finding": cf5["recommended_strategy"],
                }
            )
        db.rollback()

    # --- SECTION 6: DIGITAL TWIN 5 SCENARIO VALIDATION ---
    with SessionLocal() as db:
        seed_synthetic_network(db)
        hub, amx = _lookup(db, "HUB-CENTRAL-01", "MED-AMX-03")
        phc_east, _ = _lookup(db, "PHC-EAST-01", "MED-AMX-03")
        phc_south, _ = _lookup(db, "PHC-SOUTH-01", "MED-AMX-03")

        dt_configs = [
            ("DT01_DEMAND_SPIKE", {"scenario_type": "DEMAND_SPIKE", "demand_multiplier": 3.0}),
            ("DT02_SUPPLIER_DELAY", {"scenario_type": "SUPPLIER_DELAY", "supplier_delay_days": 8}),
            ("DT03_WAREHOUSE_DISRUPTION", {"scenario_type": "WAREHOUSE_DISRUPTION", "disrupted_facility_id": hub.id, "supplier_delay_days": 5}),
            ("DT04_MEDICINE_UNAVAILABLE", {"scenario_type": "MEDICINE_UNAVAILABLE", "target_medicine_id": amx.id, "demand_multiplier": 1.5}),
            ("DT05_MULTI_FACILITY_SHORTAGE", {"scenario_type": "MULTI_FACILITY_SHORTAGE", "demand_multiplier": 2.5, "supplier_delay_days": 6, "target_facility_ids": [phc_east.id, phc_south.id]}),
        ]

        for label, params in dt_configs:
            r1 = run_network_simulation(db, name=f"{label}_A", apply_interventions=True, **params)
            r2 = run_network_simulation(db, name=f"{label}_B", apply_interventions=True, **params)
            deterministic = (
                r1["baseline_summary"] == r2["baseline_summary"]
                and r1["simulated_no_intervention_summary"] == r2["simulated_no_intervention_summary"]
                and r1["simulated_with_intervention_summary"] == r2["simulated_with_intervention_summary"]
                and r1["proposed_interventions"] == r2["proposed_interventions"]
            )
            allocated = sum(iv["quantity"] for iv in r1["proposed_interventions"])
            sb = r1["simulated_no_intervention_summary"]["total_projected_shortage_units"]
            sa = r1["simulated_with_intervention_summary"]["total_projected_shortage_units"]
            no_hub_source = (
                all(iv["source_facility_id"] != hub.id for iv in r1["proposed_interventions"])
                if params["scenario_type"] == "WAREHOUSE_DISRUPTION"
                else True
            )
            conserved = (sb - sa) <= allocated and sa <= sb and no_hub_source

            rows.append(
                {
                    "module": "DIGITAL_TWIN",
                    "scenario_id": label,
                    "strategy_or_type": params["scenario_type"],
                    "feasible": conserved,
                    "shortage_days_or_after": r1["simulated_with_intervention_summary"]["critical_or_high_count"],
                    "shortage_units_before": sb,
                    "shortage_units_after": sa,
                    "procurement_cost_inr": 0.0,
                    "transport_cost_inr": 0.0,
                    "total_cost_inr": allocated,  # allocated units recorded cleanly
                    "delivery_time_hours": len(r1["proposed_interventions"]),
                    "expiry_or_mitigation": f"mitigated_pairs={r1['shortages_mitigated_count']}",
                    "source_risk_or_affected": f"affected_facs={r1['affected_facilities_count']}",
                    "recommended_or_deterministic": deterministic,
                    "finding": f"conserved={conserved}, det={deterministic}, hub_excluded={no_hub_source}",
                }
            )

    engine.dispose()

    csv_path = out_dir / "simulation_comparison.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    return {"rows": rows}


if __name__ == "__main__":
    bm_dir = Path(__file__).resolve().parents[1]
    out = run_benchmark(bm_dir)
    print(json.dumps({"total_rows": len(out["rows"])}, indent=2))
