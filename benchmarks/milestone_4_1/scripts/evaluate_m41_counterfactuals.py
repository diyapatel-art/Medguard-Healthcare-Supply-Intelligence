"""Evaluate Milestone 4 Baseline vs Milestone 4.1 Counterfactual Decision Intelligence
plus Multi-Axis Sensitivity Analysis (Part B).
"""

import csv
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parents[3]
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
from app.services.seed_service import seed_synthetic_network


def _lookup(db: Session, fac_code: str, med_code: str) -> tuple[HealthcareFacility, Medicine]:
    fac = db.execute(select(HealthcareFacility).where(HealthcareFacility.facility_code == fac_code)).scalar_one()
    med = db.execute(select(Medicine).where(Medicine.medicine_code == med_code)).scalar_one()
    return fac, med


def _baseline_m4_winner(scenarios: list[dict]) -> str:
    """Reproduce exact pre-M4.1 counterfactual ranking rule: lowest (shortage_days, total_cost) over feasible options."""
    feas = [s for s in scenarios if s["feasible"]]
    feas.sort(key=lambda s: (s["expected_shortage_days"], s["estimated_total_cost_inr"]))
    return feas[0]["strategy"] if feas else "DO_NOTHING"


def run_benchmark(out_dir: Path) -> dict:
    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, class_=Session)

    comparison_rows: list[dict] = []
    sensitivity_rows: list[dict] = []

    with SessionLocal() as db:
        seed_synthetic_network(db)
        phc_east, amx = _lookup(db, "PHC-EAST-01", "MED-AMX-03")
        dh_north, _ = _lookup(db, "DH-NORTH-01", "MED-AMX-03")
        _, ins = _lookup(db, "PHC-EAST-01", "MED-INS-01")
        _, pcm = _lookup(db, "PHC-EAST-01", "MED-PCM-05")
        chc_west, _ = _lookup(db, "CHC-WEST-01", "MED-AMX-03")
        phc_south, cef = _lookup(db, "PHC-SOUTH-01", "MED-CEF-07")
        hub, _ = _lookup(db, "HUB-CENTRAL-01", "MED-CEF-07")

        # Prepare Insulin demand on PHC-EAST-01 (cold chain blocked) and short-dated Ceftriaxone on CHC-WEST-01
        for off in range(1, 15):
            db.add(ConsumptionHistory(facility_id=phc_east.id, medicine_id=ins.id, usage_date=date.today() - timedelta(days=off), quantity_consumed=4))
            db.add(ConsumptionHistory(facility_id=phc_south.id, medicine_id=cef.id, usage_date=date.today() - timedelta(days=off), quantity_consumed=6))
        b_short = MedicineBatch(
            medicine_id=cef.id,
            batch_number="B-CEF-M41-SHORT",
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

        # Benchmark counterfactual cases
        cf_cases = [
            ("CF01_urgent_acute_antibiotic_surplus", phc_east.id, amx.id, None),
            ("CF02_well_stocked_zero_need", dh_north.id, amx.id, None),
            ("CF03_cold_chain_blocked_insulin", phc_east.id, ins.id, None),
            ("CF04_low_value_minor_paracetamol_gap", phc_east.id, pcm.id, 30),
            ("CF05_short_dated_ceftriaxone_critical", phc_south.id, cef.id, 95),
            ("CF06_critical_life_saving_ceftriaxone_small", phc_east.id, cef.id, 30),
        ]

        for cid, fid, mid, tqty in cf_cases:
            res = simulate_counterfactual_decisions(db, facility_id=fid, medicine_id=mid, target_quantity=tqty)
            base_winner = _baseline_m4_winner(res["scenarios"])
            imp_winner = res["recommended_strategy"]
            for s in res["scenarios"]:
                comparison_rows.append(
                    {
                        "scenario_id": cid,
                        "medicine": res["medicine_name"],
                        "criticality_tier": s["medicine_criticality"],
                        "strategy": s["strategy"],
                        "feasible": s["feasible"],
                        "expected_shortage_days": s["expected_shortage_days"],
                        "expected_shortage_units": s["expected_shortage_units"],
                        "avoided_shortage_days": s["avoided_shortage_days"],
                        "avoided_shortage_units": s["avoided_shortage_units"],
                        "procurement_cost_inr": s["estimated_procurement_cost_inr"],
                        "transport_cost_inr": s["estimated_transport_cost_inr"],
                        "handling_cost_inr": s["estimated_handling_cost_inr"],
                        "wastage_cost_inr": s["estimated_wastage_cost_inr"],
                        "total_op_cost_inr": s["estimated_total_cost_inr"],
                        "shortage_impact_ref_inr": s["shortage_impact_value_inr"],
                        "net_benefit_ref_inr": s["net_benefit_reference_inr"],
                        "baseline_m4_winner": base_winner,
                        "improved_m41_winner": imp_winner,
                        "rank_m41": s["rank"],
                        "ranking_rationale": s["ranking_rationale"],
                    }
                )

        # --- PART B.5 SENSITIVITY ANALYSIS (6 dimensions) ---
        # Axis 1: Transfer cost multiplier on Paracetamol 30u (CF04) and Amoxicillin (CF01)
        for mult in (0.25, 0.5, 1.0, 2.5, 5.0):
            r = simulate_counterfactual_decisions(db, facility_id=phc_east.id, medicine_id=amx.id, transfer_cost_multiplier=mult)
            red = next(x for x in r["scenarios"] if x["strategy"] == "REDISTRIBUTE")
            sensitivity_rows.append(
                {
                    "axis": "1_transfer_cost_multiplier",
                    "case": "PHC-EAST_Amoxicillin",
                    "param_value": f"{mult}x",
                    "recommended_strategy": r["recommended_strategy"],
                    "redist_net_ref_inr": red["net_benefit_reference_inr"],
                    "redist_total_cost_inr": red["estimated_total_cost_inr"],
                    "procure_net_ref_inr": next(x for x in r["scenarios"] if x["strategy"] == "PROCURE")["net_benefit_reference_inr"],
                }
            )

        # Axis 2: Supplier lead time escalation on PHC-EAST Amoxicillin
        for lt in (2, 4, 8, 16):
            r = simulate_counterfactual_decisions(db, facility_id=phc_east.id, medicine_id=amx.id, lead_time_override_days=lt)
            red = next(x for x in r["scenarios"] if x["strategy"] == "REDISTRIBUTE")
            proc = next(x for x in r["scenarios"] if x["strategy"] == "PROCURE")
            sensitivity_rows.append(
                {
                    "axis": "2_supplier_lead_time_days",
                    "case": "PHC-EAST_Amoxicillin",
                    "param_value": f"{lt}d",
                    "recommended_strategy": r["recommended_strategy"],
                    "redist_net_ref_inr": red["net_benefit_reference_inr"],
                    "redist_total_cost_inr": red["estimated_total_cost_inr"],
                    "procure_net_ref_inr": proc["net_benefit_reference_inr"],
                }
            )

        # Axis 3: Medicine criticality tier sweep on 30-unit gap (CF04 Paracetamol setup)
        for crit in ("LOW_PRIORITY", "STANDARD_ESSENTIAL", "ESSENTIAL_ACUTE", "CRITICAL_LIFE_SAVING"):
            r = simulate_counterfactual_decisions(
                db, facility_id=phc_east.id, medicine_id=pcm.id, target_quantity=30, criticality_override=crit
            )
            red = next(x for x in r["scenarios"] if x["strategy"] == "REDISTRIBUTE")
            proc = next(x for x in r["scenarios"] if x["strategy"] == "PROCURE")
            sensitivity_rows.append(
                {
                    "axis": "3_medicine_criticality",
                    "case": "PHC-EAST_Paracetamol_30u",
                    "param_value": crit,
                    "recommended_strategy": r["recommended_strategy"],
                    "redist_net_ref_inr": red["net_benefit_reference_inr"],
                    "redist_total_cost_inr": red["estimated_total_cost_inr"],
                    "procure_net_ref_inr": proc["net_benefit_reference_inr"],
                }
            )

        # Axis 4: Shortage-day reference weight INR/day sweep on 30-unit Paracetamol gap
        for wt in (50.0, 180.0, 400.0, 800.0):
            r = simulate_counterfactual_decisions(
                db, facility_id=phc_east.id, medicine_id=pcm.id, target_quantity=30, shortage_day_weight_inr=wt
            )
            red = next(x for x in r["scenarios"] if x["strategy"] == "REDISTRIBUTE")
            proc = next(x for x in r["scenarios"] if x["strategy"] == "PROCURE")
            sensitivity_rows.append(
                {
                    "axis": "4_shortage_day_weight_inr",
                    "case": "PHC-EAST_Paracetamol_30u",
                    "param_value": f"INR {wt:.0f}/d",
                    "recommended_strategy": r["recommended_strategy"],
                    "redist_net_ref_inr": red["net_benefit_reference_inr"],
                    "redist_total_cost_inr": red["estimated_total_cost_inr"],
                    "procure_net_ref_inr": proc["net_benefit_reference_inr"],
                }
            )

        # Axis 5: Demand surge multiplier on PHC-EAST Amoxicillin
        for dm in (0.5, 1.0, 2.0, 3.0):
            r = simulate_counterfactual_decisions(db, facility_id=phc_east.id, medicine_id=amx.id, demand_multiplier=dm)
            red = next(x for x in r["scenarios"] if x["strategy"] == "REDISTRIBUTE")
            proc = next(x for x in r["scenarios"] if x["strategy"] == "PROCURE")
            sensitivity_rows.append(
                {
                    "axis": "5_demand_multiplier",
                    "case": "PHC-EAST_Amoxicillin",
                    "param_value": f"{dm}x",
                    "recommended_strategy": r["recommended_strategy"],
                    "redist_net_ref_inr": red["net_benefit_reference_inr"],
                    "redist_total_cost_inr": red["estimated_total_cost_inr"],
                    "procure_net_ref_inr": proc["net_benefit_reference_inr"],
                }
            )

        # Axis 6: Alternative supply availability (reserve donor stock vs unblocked donor stock)
        r_avail = simulate_counterfactual_decisions(db, facility_id=phc_east.id, medicine_id=cef.id, target_quantity=30)
        sensitivity_rows.append(
            {
                "axis": "6_alternative_supply",
                "case": "PHC-EAST_Ceftriaxone_30u",
                "param_value": "donor_available",
                "recommended_strategy": r_avail["recommended_strategy"],
                "redist_net_ref_inr": next(x for x in r_avail["scenarios"] if x["strategy"] == "REDISTRIBUTE")["net_benefit_reference_inr"],
                "redist_total_cost_inr": next(x for x in r_avail["scenarios"] if x["strategy"] == "REDISTRIBUTE")["estimated_total_cost_inr"],
                "procure_net_ref_inr": next(x for x in r_avail["scenarios"] if x["strategy"] == "PROCURE")["net_benefit_reference_inr"],
            }
        )
        # Quarantine CHC-WEST and reserve HUB/DH surplus to simulate zero donor supply
        for rec in db.execute(select(InventoryRecord).where(InventoryRecord.medicine_id == cef.id)).scalars().all():
            rec.reserved_quantity = rec.quantity_on_hand
        db.flush()
        r_none = simulate_counterfactual_decisions(db, facility_id=phc_east.id, medicine_id=cef.id, target_quantity=30)
        sensitivity_rows.append(
            {
                "axis": "6_alternative_supply",
                "case": "PHC-EAST_Ceftriaxone_30u",
                "param_value": "no_donor_surplus",
                "recommended_strategy": r_none["recommended_strategy"],
                "redist_net_ref_inr": next(x for x in r_none["scenarios"] if x["strategy"] == "REDISTRIBUTE")["net_benefit_reference_inr"],
                "redist_total_cost_inr": next(x for x in r_none["scenarios"] if x["strategy"] == "REDISTRIBUTE")["estimated_total_cost_inr"],
                "procure_net_ref_inr": next(x for x in r_none["scenarios"] if x["strategy"] == "PROCURE")["net_benefit_reference_inr"],
            }
        )
        db.rollback()

    engine.dispose()

    with (out_dir / "counterfactual_baseline_vs_improved.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(comparison_rows[0].keys()))
        w.writeheader()
        w.writerows(comparison_rows)

    with (out_dir / "sensitivity_analysis.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(sensitivity_rows[0].keys()))
        w.writeheader()
        w.writerows(sensitivity_rows)

    return {"comparisons": comparison_rows, "sensitivity": sensitivity_rows}


if __name__ == "__main__":
    bm41 = Path(__file__).resolve().parents[1]
    out = run_benchmark(bm41)
    print(json.dumps({"comp_rows": len(out["comparisons"]), "sens_rows": len(out["sensitivity"])}, indent=2))
