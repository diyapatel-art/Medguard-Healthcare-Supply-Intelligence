"""Phase 5: Supply Network Digital Twin Simulation Engine.

Runs deterministic what-if shock scenarios over actual database facilities,
Truth-Engine-verified stocks, and consumption baselines, then compares
baseline vs shocked vs intervention outcomes.
"""

from datetime import datetime, timezone
import json
import math
from typing import Optional
import uuid
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.facility import HealthcareFacility
from app.models.inventory import ConsumptionHistory, InventoryRecord
from app.models.medicine import Medicine
from app.models.operations import SimulationScenario
from app.services.audit_service import record_audit_event
from app.services.geo_utils import estimate_travel_minutes, haversine_km
from app.services.stockout_service import build_stockout_batch_context, predict_facility_medicine_stockout
from app.services.truth_engine import _ensure_aware_utc


SCENARIO_TYPES = {
    "DEMAND_SPIKE",
    "SUPPLIER_DELAY",
    "WAREHOUSE_DISRUPTION",
    "MEDICINE_UNAVAILABLE",
    "MULTI_FACILITY_SHORTAGE",
}


def run_network_simulation(
    db: Session,
    *,
    name: str,
    scenario_type: str,
    demand_multiplier: float = 1.0,
    supplier_delay_days: int = 0,
    disrupted_facility_id: Optional[int] = None,
    target_facility_ids: Optional[list[int]] = None,
    target_medicine_id: Optional[int] = None,
    apply_interventions: bool = True,
    actor_user_id: Optional[int] = None,
    actor_role: str = "ADMIN",
    reference_now: Optional[datetime] = None,
) -> dict:
    """Execute and persist a supply network shock & intervention simulation."""
    if scenario_type not in SCENARIO_TYPES:
        raise ValueError(f"Unsupported scenario_type '{scenario_type}'.")

    now = _ensure_aware_utc(reference_now or datetime.now(timezone.utc))

    facilities = {
        f.id: f
        for f in db.execute(select(HealthcareFacility).where(HealthcareFacility.is_active.is_(True))).scalars().all()
    }
    medicines = {m.id: m for m in db.execute(select(Medicine)).scalars().all()}

    pairs_inv = db.execute(select(InventoryRecord.facility_id, InventoryRecord.medicine_id).distinct()).all()
    pairs_cons = db.execute(select(ConsumptionHistory.facility_id, ConsumptionHistory.medicine_id).distinct()).all()
    all_pairs = sorted(set(pairs_inv) | set(pairs_cons))

    batch_ctx = build_stockout_batch_context(db, reference_now=now)

    # Build baseline predictions
    baseline_items: list[dict] = []
    for fid, mid in all_pairs:
        fac = facilities.get(fid)
        med = medicines.get(mid)
        if fac is None or med is None:
            continue
        pred = predict_facility_medicine_stockout(db, facility=fac, medicine=med, reference_now=now, context=batch_ctx)
        baseline_items.append(pred)

    # Compute shocked predictions
    shocked_items: list[dict] = []
    target_fac_set = set(target_facility_ids or [])

    for base in baseline_items:
        fid = base["facility_id"]
        mid = base["medicine_id"]
        fac = facilities[fid]
        med = medicines[mid]

        applies_to_facility = not target_fac_set or fid in target_fac_set
        applies_to_medicine = target_medicine_id is None or mid == target_medicine_id

        eff_demand_mult = 1.0
        eff_lead_override = None
        exclude_incoming = False
        forced_unavailable = False

        if scenario_type == "DEMAND_SPIKE" and applies_to_facility and applies_to_medicine:
            eff_demand_mult = max(1.0, demand_multiplier)
        elif scenario_type == "SUPPLIER_DELAY" and applies_to_medicine:
            eff_lead_override = base["supplier_lead_time_days"] + max(1, supplier_delay_days)
            exclude_incoming = True
        elif scenario_type == "WAREHOUSE_DISRUPTION":
            if fid == disrupted_facility_id:
                forced_unavailable = True
            else:
                # Downstream facilities face delayed replenishment when hub is offline
                eff_lead_override = base["supplier_lead_time_days"] + max(3, supplier_delay_days)
        elif scenario_type == "MEDICINE_UNAVAILABLE" and (target_medicine_id is None or mid == target_medicine_id):
            eff_lead_override = 30
            exclude_incoming = True
            if demand_multiplier > 1.0:
                eff_demand_mult = demand_multiplier
        elif scenario_type == "MULTI_FACILITY_SHORTAGE":
            if applies_to_facility and applies_to_medicine:
                eff_demand_mult = max(1.5, demand_multiplier)
            if supplier_delay_days > 0:
                eff_lead_override = base["supplier_lead_time_days"] + supplier_delay_days

        if forced_unavailable:
            shocked = {
                **base,
                "confirmed_available_quantity": 0,
                "risk_category": "DISRUPTED",
                "estimated_days_until_stockout": 0.0,
                "expected_shortage_quantity": base["expected_shortage_quantity"] or 0,
            }
        else:
            shocked = predict_facility_medicine_stockout(
                db,
                facility=fac,
                medicine=med,
                reference_now=now,
                demand_multiplier=eff_demand_mult,
                lead_time_override_days=eff_lead_override,
                exclude_incoming=exclude_incoming,
                context=batch_ctx,
            )
        shocked_items.append(shocked)

    # Identify affected pairs (worsened risk or critical/high shortage)
    risk_severity = {"LOW": 0, "MODERATE": 1, "HIGH": 2, "CRITICAL": 3, "DISRUPTED": 4}
    affected_pairs: list[dict] = []
    baseline_map = {(b["facility_id"], b["medicine_id"]): b for b in baseline_items}

    # Simulated intervention pass: match at-risk pairs with non-disrupted surplus facilities
    # Track simulated remaining transferable surplus per (facility_id, medicine_id)
    surplus_pool: dict[tuple[int, int], int] = {}
    for item in shocked_items:
        fid = item["facility_id"]
        mid = item["medicine_id"]
        if fid == disrupted_facility_id or item["risk_category"] in ("CRITICAL", "HIGH", "DISRUPTED"):
            surplus_pool[(fid, mid)] = 0
            continue
        protected = item["effective_safety_stock"] + int(
            math.ceil(item["avg_daily_consumption"] * item["supplier_lead_time_days"])
        )
        surplus_pool[(fid, mid)] = max(0, item["confirmed_available_quantity"] - protected)

    proposed_interventions: list[dict] = []
    post_intervention_risks: dict[tuple[int, int], str] = {}
    allocated_by_pair: dict[tuple[int, int], int] = {}

    for item in shocked_items:
        key = (item["facility_id"], item["medicine_id"])
        base = baseline_map[key]
        worsened = risk_severity.get(item["risk_category"], 0) > risk_severity.get(base["risk_category"], 0)
        is_at_risk = item["risk_category"] in ("CRITICAL", "HIGH", "DISRUPTED")

        if worsened or is_at_risk:
            affected_pairs.append(
                {
                    "facility_id": item["facility_id"],
                    "facility_code": item["facility_code"],
                    "facility_name": item["facility_name"],
                    "medicine_id": item["medicine_id"],
                    "medicine_code": item["medicine_code"],
                    "medicine_name": item["medicine_name"],
                    "baseline_risk": base["risk_category"],
                    "simulated_risk": item["risk_category"],
                    "baseline_days_until_stockout": base["estimated_days_until_stockout"],
                    "simulated_days_until_stockout": item["estimated_days_until_stockout"],
                    "simulated_shortage_quantity": item["expected_shortage_quantity"],
                }
            )

        if apply_interventions and item["risk_category"] in ("CRITICAL", "HIGH"):
            med = medicines[item["medicine_id"]]
            recv_fac = facilities[item["facility_id"]]
            if med.storage_requirement == "COLD_CHAIN" and not recv_fac.cold_chain_capable:
                post_intervention_risks[key] = item["risk_category"]
                continue

            needed = item["expected_shortage_quantity"] or max(20, item["effective_safety_stock"])
            # Find nearest non-disrupted source with available simulated surplus
            best_src = None
            best_dist = 1e9
            for (src_fid, src_mid), avail_surplus in surplus_pool.items():
                if src_mid != item["medicine_id"] or src_fid == item["facility_id"] or avail_surplus <= 0:
                    continue
                src_fac = facilities[src_fid]
                dist = haversine_km(src_fac.latitude, src_fac.longitude, recv_fac.latitude, recv_fac.longitude)
                if dist < best_dist:
                    best_dist = dist
                    best_src = src_fid

            if best_src is not None and needed > 0:
                alloc = min(needed, surplus_pool[(best_src, item["medicine_id"])])
                if alloc > 0:
                    surplus_pool[(best_src, item["medicine_id"])] -= alloc
                    allocated_by_pair[key] = alloc
                    src_fac = facilities[best_src]
                    proposed_interventions.append(
                        {
                            "action": "REDISTRIBUTE",
                            "source_facility_id": best_src,
                            "source_facility_code": src_fac.facility_code,
                            "source_facility_name": src_fac.name,
                            "destination_facility_id": recv_fac.id,
                            "destination_facility_code": recv_fac.facility_code,
                            "destination_facility_name": recv_fac.name,
                            "medicine_id": med.id,
                            "medicine_name": med.name,
                            "quantity": alloc,
                            "distance_km": best_dist,
                            "estimated_travel_minutes": estimate_travel_minutes(best_dist),
                        }
                    )
                    if alloc >= needed:
                        post_intervention_risks[key] = "LOW"
                    elif alloc >= needed * 0.5:
                        post_intervention_risks[key] = "MODERATE"
                    else:
                        post_intervention_risks[key] = item["risk_category"]
                    continue

        post_intervention_risks[key] = item["risk_category"]

    def _summarize(
        items: list[dict],
        override_risks: Optional[dict[tuple[int, int], str]] = None,
        allocations: Optional[dict[tuple[int, int], int]] = None,
    ) -> dict:
        counts = {"CRITICAL": 0, "HIGH": 0, "MODERATE": 0, "LOW": 0, "DISRUPTED": 0}
        total_shortage = 0
        for it in items:
            pair_key = (it["facility_id"], it["medicine_id"])
            rk = override_risks[pair_key] if override_risks else it["risk_category"]
            counts[rk] = counts.get(rk, 0) + 1
            raw_shortage = it["expected_shortage_quantity"] or 0
            if raw_shortage > 0 and (rk in ("CRITICAL", "HIGH", "DISRUPTED", "MODERATE") or allocations):
                mitigated = allocations.get(pair_key, 0) if allocations else 0
                total_shortage += max(0, raw_shortage - mitigated)
        return {
            "risk_counts": counts,
            "critical_or_high_count": counts["CRITICAL"] + counts["HIGH"] + counts["DISRUPTED"],
            "total_projected_shortage_units": total_shortage,
        }

    baseline_summary = _summarize(baseline_items)
    shocked_summary = _summarize(shocked_items)
    intervention_summary = _summarize(shocked_items, post_intervention_risks, allocated_by_pair)
    shortages_mitigated = max(
        0,
        shocked_summary["critical_or_high_count"] - intervention_summary["critical_or_high_count"],
    )

    params_payload = {
        "scenario_type": scenario_type,
        "demand_multiplier": demand_multiplier,
        "supplier_delay_days": supplier_delay_days,
        "disrupted_facility_id": disrupted_facility_id,
        "target_facility_ids": target_facility_ids or [],
        "target_medicine_id": target_medicine_id,
        "apply_interventions": apply_interventions,
    }
    result_payload = {
        "baseline_summary": baseline_summary,
        "simulated_no_intervention_summary": shocked_summary,
        "simulated_with_intervention_summary": intervention_summary,
        "shortages_mitigated_count": shortages_mitigated,
        "affected_facilities_count": len({a["facility_id"] for a in affected_pairs}),
        "affected_pairs": affected_pairs,
        "proposed_interventions": proposed_interventions,
        "assumptions": [
            "Simulation operates on actual database confirmed stocks and 30-day synthetic consumption rates.",
            "Redistribution interventions strictly exclude disrupted facilities and preserve donor safety stocks.",
            "Estimated outcomes are deterministic stress-test projections, not guaranteed real-world results.",
        ],
    }

    scenario_code = f"SIM-{uuid.uuid4().hex[:8].upper()}"
    scenario = SimulationScenario(
        scenario_code=scenario_code,
        name=name,
        scenario_type=scenario_type,
        parameters_json=json.dumps(params_payload),
        results_json=json.dumps(result_payload, default=str),
        created_by_user_id=actor_user_id,
    )
    db.add(scenario)
    db.flush()

    record_audit_event(
        db,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="NETWORK_SIMULATION_EXECUTED",
        entity_type="simulation_scenario",
        entity_id=scenario.id,
        details={
            "scenario_code": scenario_code,
            "scenario_type": scenario_type,
            "affected_facilities": result_payload["affected_facilities_count"],
            "shortages_mitigated": shortages_mitigated,
        },
    )
    db.commit()
    db.refresh(scenario)

    return {
        "id": scenario.id,
        "scenario_code": scenario.scenario_code,
        "name": scenario.name,
        "scenario_type": scenario.scenario_type,
        "parameters": params_payload,
        "created_at": scenario.created_at,
        **result_payload,
    }
