"""Phase 4 / Milestone 4.1: Counterfactual Decision Intelligence Simulator.

Evaluates DO_NOTHING, REDISTRIBUTE, PROCURE, and HYBRID in two explicit stages:
1. Strict Feasibility Filtering (Truth Engine, donor protected reserve, storage/handling, expiry, ETAs).
2. Transparent Operational Cost vs. Criticality-Weighted Shortage Impact Ranking
   with explicit configurable assumptions and full ranking explanations.
"""

from datetime import datetime, timezone
import math
from typing import Optional
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.facility import HealthcareFacility
from app.models.medicine import Medicine
from app.services.expiry_service import analyze_expiry_and_fefo
from app.services.redistribution_service import (
    BASE_DISPATCH_COST_INR,
    COLD_CHAIN_SURCHARGE_INR,
    PER_KM_TRANSPORT_COST_INR,
    evaluate_redistribution_options,
)
from app.services.stockout_service import (
    DEFAULT_SUPPLIER_RELIABILITY,
    _reconcile_incoming_pipeline,
    build_stockout_batch_context,
    predict_facility_medicine_stockout,
)


EVALUATION_HORIZON_DAYS = 14
SUPPLIER_FREIGHT_FLAT_INR = 450.0
DEFAULT_SHORTAGE_DAY_WEIGHT_INR = 180.0

HANDLING_COST_BY_STORAGE_INR = {
    "COLD_CHAIN": 120.0,
    "CONTROLLED": 95.0,
    "AMBIENT": 35.0,
}

CRITICALITY_MULTIPLIERS = {
    "CRITICAL_LIFE_SAVING": 3.0,
    "ESSENTIAL_ACUTE": 1.5,
    "STANDARD_ESSENTIAL": 0.75,
    "LOW_PRIORITY": 0.40,
}


def resolve_medicine_criticality(medicine: Medicine, override: Optional[str] = None) -> tuple[str, float]:
    """Derive transparent medicine criticality tier from catalog attributes (or explicit override)."""
    if override and override in CRITICALITY_MULTIPLIERS:
        return override, CRITICALITY_MULTIPLIERS[override]
    if medicine.storage_requirement == "COLD_CHAIN" or medicine.category in (
        "Critical Care",
        "Maternal Health",
        "Endocrine",
    ):
        tier = "CRITICAL_LIFE_SAVING"
    elif medicine.is_essential and medicine.category in ("Antibiotic", "Respiratory", "Gastrointestinal"):
        tier = "ESSENTIAL_ACUTE"
    elif medicine.is_essential:
        tier = "STANDARD_ESSENTIAL"
    else:
        tier = "LOW_PRIORITY"
    return tier, CRITICALITY_MULTIPLIERS[tier]


def _simulate_horizon_outcomes(
    *,
    starting_stock: int,
    daily_demand: float,
    arrivals_by_day: dict[int, int],
    horizon_days: int = EVALUATION_HORIZON_DAYS,
) -> tuple[float, int]:
    """Estimate expected shortage days and unmet shortage units over planning horizon."""
    if daily_demand <= 0:
        return 0.0, 0

    stock = float(starting_stock)
    shortage_days = 0.0
    shortage_units = 0.0
    for day in range(horizon_days):
        stock += float(arrivals_by_day.get(day, 0))
        if stock >= daily_demand:
            stock -= daily_demand
        elif stock > 0:
            unmet = daily_demand - stock
            shortage_days += unmet / daily_demand
            shortage_units += unmet
            stock = 0.0
        else:
            shortage_days += 1.0
            shortage_units += daily_demand
    return round(shortage_days, 1), int(round(shortage_units))


def simulate_counterfactual_decisions(
    db: Session,
    *,
    facility_id: int,
    medicine_id: int,
    target_quantity: Optional[int] = None,
    reference_now: Optional[datetime] = None,
    shortage_day_weight_inr: float = DEFAULT_SHORTAGE_DAY_WEIGHT_INR,
    transfer_cost_multiplier: float = 1.0,
    lead_time_override_days: Optional[int] = None,
    demand_multiplier: float = 1.0,
    criticality_override: Optional[str] = None,
) -> dict:
    """Simulate and transparently rank 4 counterfactual strategies for an at-risk facility + medicine."""
    now = reference_now or datetime.now(timezone.utc)
    facility = db.execute(select(HealthcareFacility).where(HealthcareFacility.id == facility_id)).scalar_one_or_none()
    medicine = db.execute(select(Medicine).where(Medicine.id == medicine_id)).scalar_one_or_none()
    if facility is None or medicine is None:
        raise ValueError("Facility or medicine not found.")

    batch_context = build_stockout_batch_context(db, medicine_id=medicine_id, reference_now=now)
    pred = predict_facility_medicine_stockout(
        db,
        facility=facility,
        medicine=medicine,
        reference_now=now,
        demand_multiplier=demand_multiplier,
        lead_time_override_days=lead_time_override_days,
        context=batch_context,
    )
    redist = evaluate_redistribution_options(
        db,
        receiving_facility_id=facility_id,
        medicine_id=medicine_id,
        requested_quantity=target_quantity,
        reference_now=now,
        context=batch_context,
    )
    expiry_reports = analyze_expiry_and_fefo(
        db, facility_id=facility_id, medicine_id=medicine_id, reference_now=now
    )
    local_expiry_wastage_units = sum(r["projected_unused_units_at_expiry"] for r in expiry_reports)

    confirmed_stock = pred["confirmed_available_quantity"]
    daily_demand = pred["avg_daily_consumption"]
    lead_time = pred["supplier_lead_time_days"]
    pipe = _reconcile_incoming_pipeline(
        today=now.date(),
        proc_orders=batch_context.proc_orders_by_pair.get((facility_id, medicine_id), []),
        inbound_transfers=batch_context.inbound_transfers_by_pair.get((facility_id, medicine_id), []),
        receipt_txs=batch_context.receipt_tx_by_pair.get((facility_id, medicine_id), []),
        supplier_reliability=DEFAULT_SUPPLIER_RELIABILITY,
    )
    base_arrivals, base_incoming = pipe["arrivals_by_day"], pipe["total_incoming"]
    horizon_need = max(
        0,
        target_quantity
        or pred["recommended_procurement_quantity"]
        or (int(math.ceil(daily_demand * EVALUATION_HORIZON_DAYS)) if daily_demand > 0 else 0),
    )

    crit_tier, crit_mult = resolve_medicine_criticality(medicine, criticality_override)
    base_handling_inr = HANDLING_COST_BY_STORAGE_INR.get(medicine.storage_requirement, 35.0)
    top_source = redist["recommended_sources"][0] if (redist["transfer_feasible"] and redist["recommended_sources"]) else None

    # --- Strategy 1: DO_NOTHING (Baseline Reference) ---
    s1_days, s1_units = _simulate_horizon_outcomes(
        starting_stock=confirmed_stock,
        daily_demand=daily_demand,
        arrivals_by_day=base_arrivals,
    )
    s1_wastage_cost = round(local_expiry_wastage_units * medicine.unit_cost_inr, 2)
    s1 = {
        "strategy": "DO_NOTHING",
        "label": "Do Nothing (Monitor Existing Pipeline)",
        "feasible": True,
        "expected_shortage_days": s1_days,
        "expected_shortage_units": s1_units,
        "quantity_available_over_horizon": confirmed_stock + base_incoming,
        "expected_delivery_time_hours": None,
        "estimated_procurement_cost_inr": 0.0,
        "estimated_transport_cost_inr": 0.0,
        "estimated_handling_cost_inr": 0.0,
        "estimated_wastage_cost_inr": s1_wastage_cost,
        "estimated_total_cost_inr": 0.0,  # Operational intervention spend above baseline is 0
        "effective_cost_including_wastage_inr": s1_wastage_cost,
        "avoided_shortage_days": 0.0,
        "avoided_shortage_units": 0,
        "shortage_impact_value_inr": 0.0,
        "net_benefit_reference_inr": 0.0,
        "cost_per_shortage_day_avoided": None,
        "assumption_sensitive": False,
        "medicine_criticality": crit_tier,
        "expiry_wastage_risk": "HIGH" if local_expiry_wastage_units > 0 else "LOW",
        "risk_to_supplying_facility": "NONE",
        "summary": (
            f"Relies solely on {confirmed_stock} confirmed units (+{base_incoming} incoming), "
            f"resulting in ~{s1_days} shortage days ({s1_units} unmet units) over {EVALUATION_HORIZON_DAYS} days."
        ),
    }

    def _score_intervention(
        *,
        s_days: float,
        s_units: int,
        proc_cost: float,
        trans_cost: float,
        hand_cost: float,
        wastage_cost: float,
    ) -> dict:
        avoided_days = max(0.0, round(s1_days - s_days, 1))
        avoided_units = max(0, s1_units - s_units)
        op_cost = round(proc_cost + trans_cost + hand_cost, 2)
        total_with_wastage = round(op_cost + wastage_cost, 2)
        impact_ref = round(
            crit_mult * (avoided_days * shortage_day_weight_inr + avoided_units * medicine.unit_cost_inr),
            2,
        )
        net_ref = round(impact_ref - total_with_wastage, 2)
        c_per_day = round(total_with_wastage / avoided_days, 2) if avoided_days > 0 else None
        return {
            "estimated_procurement_cost_inr": round(proc_cost, 2),
            "estimated_transport_cost_inr": round(trans_cost, 2),
            "estimated_handling_cost_inr": round(hand_cost, 2),
            "estimated_wastage_cost_inr": round(wastage_cost, 2),
            "estimated_total_cost_inr": round(op_cost, 2),
            "effective_cost_including_wastage_inr": total_with_wastage,
            "avoided_shortage_days": avoided_days,
            "avoided_shortage_units": avoided_units,
            "shortage_impact_value_inr": impact_ref,
            "net_benefit_reference_inr": net_ref,
            "cost_per_shortage_day_avoided": c_per_day,
            "medicine_criticality": crit_tier,
        }

    # --- Strategy 2: REDISTRIBUTE ---
    if top_source is not None:
        redist_qty = top_source["recommended_quantity"]
        arrivals_redist = dict(base_arrivals)
        arrivals_redist[0] = arrivals_redist.get(0, 0) + redist_qty
        s2_days, s2_units = _simulate_horizon_outcomes(
            starting_stock=confirmed_stock,
            daily_demand=daily_demand,
            arrivals_by_day=arrivals_redist,
        )
        s2_delivery_hours = round(top_source["estimated_travel_minutes"] / 60.0, 2)
        s2_trans_cost = round(top_source["estimated_transport_cost_inr"] * transfer_cost_multiplier, 2)
        days_left = max(1, top_source["days_to_expiry"] - 1)
        consumable_before_exp = daily_demand * days_left
        extra_wastage_units = 0
        if top_source["days_to_expiry"] <= 60:
            if (confirmed_stock + redist_qty) > consumable_before_exp and daily_demand > 0:
                s2_expiry_risk = "ELEVATED_EXPIRY_RISK"
                extra_wastage_units = max(0, int(round((confirmed_stock + redist_qty) - consumable_before_exp)))
            else:
                s2_expiry_risk = "REDUCED_VIA_FEFO"
        else:
            s2_expiry_risk = "LOW"

        s2_scores = _score_intervention(
            s_days=s2_days,
            s_units=s2_units,
            proc_cost=0.0,
            trans_cost=s2_trans_cost,
            hand_cost=base_handling_inr,
            wastage_cost=round(extra_wastage_units * medicine.unit_cost_inr, 2),
        )
        s2 = {
            "strategy": "REDISTRIBUTE",
            "label": f"Redistribute from {top_source['source_facility_name']}",
            "feasible": True,
            "expected_shortage_days": s2_days,
            "expected_shortage_units": s2_units,
            "quantity_available_over_horizon": confirmed_stock + base_incoming + redist_qty,
            "expected_delivery_time_hours": s2_delivery_hours,
            "expiry_wastage_risk": s2_expiry_risk,
            "risk_to_supplying_facility": top_source["risk_to_supplier"],
            "recommended_source_facility_id": top_source["source_facility_id"],
            "recommended_quantity": redist_qty,
            **s2_scores,
            "summary": (
                f"Transfers {redist_qty} verified {medicine.unit} in ~{top_source['estimated_travel_minutes']} min, "
                f"cutting shortage by {s2_scores['avoided_shortage_days']}d ({s2_scores['avoided_shortage_units']} units) "
                f"at INR {s2_scores['estimated_total_cost_inr']} operational cost."
            ),
        }
    else:
        s2 = {
            "strategy": "REDISTRIBUTE",
            "label": "Inter-Facility Redistribution",
            "feasible": False,
            "expected_shortage_days": s1_days,
            "expected_shortage_units": s1_units,
            "quantity_available_over_horizon": confirmed_stock + base_incoming,
            "expected_delivery_time_hours": None,
            "estimated_procurement_cost_inr": 0.0,
            "estimated_transport_cost_inr": 0.0,
            "estimated_handling_cost_inr": 0.0,
            "estimated_wastage_cost_inr": 0.0,
            "estimated_total_cost_inr": 0.0,
            "avoided_shortage_days": 0.0,
            "avoided_shortage_units": 0,
            "shortage_impact_value_inr": 0.0,
            "net_benefit_reference_inr": -1e9,
            "cost_per_shortage_day_avoided": None,
            "medicine_criticality": crit_tier,
            "expiry_wastage_risk": "HIGH" if local_expiry_wastage_units > 0 else "LOW",
            "risk_to_supplying_facility": "BLOCKED",
            "summary": redist.get("blocking_reason") or "No eligible source facility has safe transferable surplus.",
        }

    # --- Strategy 3: PROCURE ---
    procure_qty = max(1, horizon_need)
    if horizon_need <= 0 and s1_days == 0.0:
        procure_qty = 0
    arrivals_procure = dict(base_arrivals)
    if procure_qty > 0:
        arrivals_procure[lead_time] = arrivals_procure.get(lead_time, 0) + procure_qty
    s3_days, s3_units = _simulate_horizon_outcomes(
        starting_stock=confirmed_stock,
        daily_demand=daily_demand,
        arrivals_by_day=arrivals_procure,
    )
    s3_proc_cost = round(procure_qty * medicine.unit_cost_inr, 2)
    s3_trans_cost = SUPPLIER_FREIGHT_FLAT_INR if procure_qty > 0 else 0.0
    s3_hand_cost = round(base_handling_inr * 0.5, 2) if procure_qty > 0 else 0.0
    s3_scores = _score_intervention(
        s_days=s3_days,
        s_units=s3_units,
        proc_cost=s3_proc_cost,
        trans_cost=s3_trans_cost,
        hand_cost=s3_hand_cost,
        wastage_cost=0.0,
    )
    s3 = {
        "strategy": "PROCURE",
        "label": f"Direct Supplier Procurement ({lead_time}-day lead time)",
        "feasible": True,
        "expected_shortage_days": s3_days,
        "expected_shortage_units": s3_units,
        "quantity_available_over_horizon": confirmed_stock + base_incoming + procure_qty,
        "expected_delivery_time_hours": float(lead_time * 24) if procure_qty > 0 else None,
        "expiry_wastage_risk": "LOW",
        "risk_to_supplying_facility": "NONE",
        "recommended_quantity": procure_qty,
        **s3_scores,
        "summary": (
            f"Orders {procure_qty} {medicine.unit} arriving in {lead_time} days; "
            f"avoids {s3_scores['avoided_shortage_days']} shortage days (leaves {s3_days}d before arrival)."
        ),
    }

    # --- Strategy 4: HYBRID (Bridge gap + procure remaining) ---
    if top_source is not None:
        bridge_needed = max(1, int(math.ceil(daily_demand * lead_time)) + pred["configured_safety_stock"] - confirmed_stock)
        bridge_qty = min(top_source["recommended_quantity"], bridge_needed)
        remainder_procure_qty = max(0, procure_qty - bridge_qty)

        arrivals_hybrid = dict(base_arrivals)
        arrivals_hybrid[0] = arrivals_hybrid.get(0, 0) + bridge_qty
        if remainder_procure_qty > 0:
            arrivals_hybrid[lead_time] = arrivals_hybrid.get(lead_time, 0) + remainder_procure_qty

        s4_days, s4_units = _simulate_horizon_outcomes(
            starting_stock=confirmed_stock,
            daily_demand=daily_demand,
            arrivals_by_day=arrivals_hybrid,
        )
        s4_proc_cost = round(remainder_procure_qty * medicine.unit_cost_inr, 2)
        s4_trans_cost = round(
            (top_source["estimated_transport_cost_inr"] * transfer_cost_multiplier)
            + (SUPPLIER_FREIGHT_FLAT_INR if remainder_procure_qty > 0 else 0.0),
            2,
        )
        s4_hand_cost = round(base_handling_inr + (base_handling_inr * 0.5 if remainder_procure_qty > 0 else 0.0), 2)
        s4_scores = _score_intervention(
            s_days=s4_days,
            s_units=s4_units,
            proc_cost=s4_proc_cost,
            trans_cost=s4_trans_cost,
            hand_cost=s4_hand_cost,
            wastage_cost=0.0,
        )
        s4 = {
            "strategy": "HYBRID",
            "label": "Hybrid (Immediate Bridge Transfer + Supplier Replenishment)",
            "feasible": True,
            "expected_shortage_days": s4_days,
            "expected_shortage_units": s4_units,
            "quantity_available_over_horizon": confirmed_stock + base_incoming + bridge_qty + remainder_procure_qty,
            "expected_delivery_time_hours": round(top_source["estimated_travel_minutes"] / 60.0, 2),
            "expiry_wastage_risk": "REDUCED_VIA_FEFO" if top_source["days_to_expiry"] <= 60 else "LOW",
            "risk_to_supplying_facility": "NONE" if bridge_qty < top_source["recommended_quantity"] else top_source["risk_to_supplier"],
            "recommended_source_facility_id": top_source["source_facility_id"],
            "bridge_transfer_quantity": bridge_qty,
            "procurement_quantity": remainder_procure_qty,
            **s4_scores,
            "summary": (
                f"Bridges {lead_time}-day lead time with {bridge_qty} units and procures {remainder_procure_qty} units; "
                f"avoids {s4_scores['avoided_shortage_days']} shortage days at INR {s4_scores['estimated_total_cost_inr']}."
            ),
        }
    else:
        s4 = {
            **s3,
            "strategy": "HYBRID",
            "label": "Hybrid (No Transfer Surplus — Blocked)",
            "feasible": False,
            "net_benefit_reference_inr": -1e9,
            "summary": "No safe transfer surplus available to bridge supplier lead time; hybrid infeasible.",
        }

    # Stage 2 Ranking: Feasible strategies ordered by net_benefit_reference_inr descending, then lowest shortage days & lowest cost
    scenarios = [s1, s2, s3, s4]
    feasible_options = [s for s in scenarios if s["feasible"]]
    feasible_options.sort(
        key=lambda s: (-s["net_benefit_reference_inr"], s["expected_shortage_days"], s["estimated_total_cost_inr"])
    )
    best_strategy = feasible_options[0]["strategy"] if feasible_options else "DO_NOTHING"

    def _winner_for_assumptions(w_day: float, *, include_unit_term: bool = True) -> str:
        scored: list[tuple[float, float, float, str]] = []
        for s in feasible_options:
            if s["strategy"] == "DO_NOTHING":
                net = 0.0
            else:
                unit_part = (s["avoided_shortage_units"] * medicine.unit_cost_inr) if include_unit_term else 0.0
                imp = crit_mult * (s["avoided_shortage_days"] * w_day + unit_part)
                net = round(imp - s["effective_cost_including_wastage_inr"], 2)
            scored.append((-net, s["expected_shortage_days"], s["estimated_total_cost_inr"], s["strategy"]))
        scored.sort()
        return scored[0][3] if scored else "DO_NOTHING"

    alt_winners = {
        "w_0.5x": _winner_for_assumptions(shortage_day_weight_inr * 0.5, include_unit_term=True),
        "w_2.0x": _winner_for_assumptions(shortage_day_weight_inr * 2.0, include_unit_term=True),
        "no_unit_term": _winner_for_assumptions(shortage_day_weight_inr, include_unit_term=False),
    }
    is_assumption_sensitive = any(w != best_strategy for w in alt_winners.values())
    sensitivity_note = (
        f" [Weight-sensitive: flips under { {k: v for k, v in alt_winners.items() if v != best_strategy} }]"
        if is_assumption_sensitive
        else ""
    )

    rank_lookup = {s["strategy"]: idx for idx, s in enumerate(feasible_options, start=1)}
    for s in scenarios:
        s["assumption_sensitive"] = is_assumption_sensitive
        if not s["feasible"]:
            s["rank"] = None
            s["ranking_rationale"] = f"Eliminated in Stage 1 (Infeasible): {s['summary']}"
        elif s["strategy"] == "DO_NOTHING":
            s["rank"] = rank_lookup["DO_NOTHING"]
            if best_strategy == "DO_NOTHING":
                s["ranking_rationale"] = (
                    "Ranked #1: Either baseline shortage is 0 or all feasible interventions cost more than the configured decision-score weight."
                    + sensitivity_note
                )
            else:
                s["ranking_rationale"] = (
                    f"Ranked #{s['rank']}: Baseline leaves {s1_days}d ({s1_units} units) unmet; justified interventions yield higher decision score."
                )
        else:
            s["rank"] = rank_lookup[s["strategy"]]
            verdict = "exceeds" if s["net_benefit_reference_inr"] >= 0 else "falls below"
            s["ranking_rationale"] = (
                f"Ranked #{s['rank']}: Heuristic decision score ({s['shortage_impact_value_inr']} ref units, tier={crit_tier} x{crit_mult}; not audited accounting profit) "
                f"{verdict} measured operational/wastage cost (INR {s['effective_cost_including_wastage_inr']}), net_ref={s['net_benefit_reference_inr']:+.1f}."
                + (sensitivity_note if s["rank"] == 1 else "")
            )

    assumptions_list = [
        f"Evaluated over a {EVALUATION_HORIZON_DAYS}-day operational window with Stage 1 feasibility gating prior to ranking.",
        f"Measured INR operational spend separates procurement, transport (INR {BASE_DISPATCH_COST_INR:.0f} + {PER_KM_TRANSPORT_COST_INR:.0f}/km, {transfer_cost_multiplier:.2f}x), handling (INR {base_handling_inr:.0f}), freight (INR {SUPPLIER_FREIGHT_FLAT_INR:.0f}), and wastage.",
        f"Ranking index pairs avoided shortage days (weight INR {shortage_day_weight_inr:.0f}/day) and avoided unmet unit value under criticality '{crit_tier}' (x{crit_mult}); treat net_benefit_reference_inr as a parameterized ranking index rather than audited financial savings.",
    ]
    if is_assumption_sensitive:
        assumptions_list.append(
            f"Assumption-sensitivity alert: top recommendation '{best_strategy}' changes under [0.5x, 2.0x] day-weight bounds or when excluding unit-cost overlap ({alt_winners})."
        )

    return {
        "facility_id": facility.id,
        "facility_code": facility.facility_code,
        "facility_name": facility.name,
        "medicine_id": medicine.id,
        "medicine_code": medicine.medicine_code,
        "medicine_name": medicine.name,
        "unit": medicine.unit,
        "evaluation_horizon_days": EVALUATION_HORIZON_DAYS,
        "current_confirmed_stock": confirmed_stock,
        "avg_daily_consumption": daily_demand,
        "current_risk_category": pred["risk_category"],
        "recommended_strategy": best_strategy,
        "scenarios": scenarios,
        "assumptions": assumptions_list,
        "disclaimer": (
            "Counterfactual comparisons use explicit configurable assumptions and synthetic cost/demand models; "
            "recommendations depend on criticality and shortage-weight parameters and are not guaranteed operational or clinical outcomes."
        ),
    }
