"""Phase 3: Smart Redistribution Engine.

Evaluates safe inter-facility medicine transfers while enforcing Truth Engine checks,
protecting supplying facilities' safety stock & predicted demand, enforcing storage
and shelf-life constraints, and ranking feasible sources transparently.
"""

from datetime import date, datetime, timezone
import math
from typing import Optional
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.models.facility import HealthcareFacility
from app.models.inventory import InventoryRecord
from app.models.medicine import Medicine
from app.models.operations import CourierProfile, TransferRequest
from app.services.geo_utils import estimate_travel_minutes, haversine_km
from app.services.stockout_service import (
    DEFAULT_LEAD_TIME_DAYS,
    StockoutBatchContext,
    _stats_from_dated_rows,
    build_stockout_batch_context,
    predict_facility_medicine_stockout,
)
from app.services.truth_engine import VerificationStatus, _ensure_aware_utc


BASE_DISPATCH_COST_INR = 250.0
PER_KM_TRANSPORT_COST_INR = 18.0
COLD_CHAIN_SURCHARGE_INR = 150.0


def evaluate_redistribution_options(
    db: Session,
    *,
    receiving_facility_id: int,
    medicine_id: int,
    requested_quantity: Optional[int] = None,
    reference_now: Optional[datetime] = None,
    context: Optional[StockoutBatchContext] = None,
) -> dict:
    """Evaluate and rank safe source facilities for redistributing medicine to a needy facility."""
    settings = get_settings()
    now = _ensure_aware_utc(reference_now or datetime.now(timezone.utc))
    today = now.date()

    receiver = db.execute(
        select(HealthcareFacility).where(HealthcareFacility.id == receiving_facility_id)
    ).scalar_one_or_none()
    medicine = db.execute(select(Medicine).where(Medicine.id == medicine_id)).scalar_one_or_none()
    if receiver is None or medicine is None:
        raise ValueError("Receiving facility or medicine not found.")

    batch_context = context or build_stockout_batch_context(
        db, medicine_id=medicine_id, reference_now=now
    )
    receiver_pred = predict_facility_medicine_stockout(
        db,
        facility=receiver,
        medicine=medicine,
        reference_now=now,
        context=batch_context,
    )
    has_projected_need = (
        receiver_pred["recommended_procurement_quantity"] > 0
        or (receiver_pred["expected_shortage_quantity"] or 0) > 0
        or receiver_pred["risk_category"] in ("CRITICAL", "HIGH", "MODERATE")
    )
    if requested_quantity is None and not has_projected_need:
        return {
            "receiving_facility_id": receiver.id,
            "receiving_facility_code": receiver.facility_code,
            "receiving_facility_name": receiver.name,
            "medicine_id": medicine.id,
            "medicine_code": medicine.medicine_code,
            "medicine_name": medicine.name,
            "unit": medicine.unit,
            "storage_requirement": medicine.storage_requirement,
            "receiving_risk_category": receiver_pred["risk_category"],
            "receiving_confirmed_stock": receiver_pred["confirmed_available_quantity"],
            "target_quantity": 0,
            "transfer_feasible": False,
            "blocking_reason": (
                f"Receiving facility {receiver.name} has sufficient confirmed stock "
                f"({receiver_pred['confirmed_available_quantity']} {medicine.unit}) and no projected shortage."
            ),
            "recommended_sources": [],
            "rejected_sources": [],
        }

    target_needed = (
        requested_quantity
        if requested_quantity is not None and requested_quantity > 0
        else max(1, receiver_pred["recommended_procurement_quantity"] or receiver_pred["expected_shortage_quantity"] or 1)
    )

    # Check receiving facility storage compatibility
    if medicine.storage_requirement == "COLD_CHAIN" and not receiver.cold_chain_capable:
        return {
            "receiving_facility_id": receiver.id,
            "receiving_facility_code": receiver.facility_code,
            "receiving_facility_name": receiver.name,
            "medicine_id": medicine.id,
            "medicine_code": medicine.medicine_code,
            "medicine_name": medicine.name,
            "storage_requirement": medicine.storage_requirement,
            "receiving_risk_category": receiver_pred["risk_category"],
            "target_quantity": target_needed,
            "transfer_feasible": False,
            "blocking_reason": (
                f"Receiving facility {receiver.name} is not certified for {medicine.storage_requirement} storage."
            ),
            "recommended_sources": [],
            "rejected_sources": [],
        }

    # Check courier handling capability in network
    courier_stmt = select(CourierProfile).where(CourierProfile.is_available.is_(True))
    if medicine.storage_requirement == "COLD_CHAIN":
        courier_stmt = courier_stmt.where(CourierProfile.cold_chain_certified.is_(True))
    elif medicine.storage_requirement == "CONTROLLED":
        courier_stmt = courier_stmt.where(CourierProfile.controlled_substance_certified.is_(True))
    eligible_couriers = db.execute(courier_stmt).scalars().all()
    has_handling_courier = len(eligible_couriers) > 0

    # Gather all inventory records for this medicine across other active facilities
    candidate_records = db.execute(
        select(InventoryRecord)
        .options(
            joinedload(InventoryRecord.facility),
            joinedload(InventoryRecord.batch),
        )
        .where(
            InventoryRecord.medicine_id == medicine_id,
            InventoryRecord.facility_id != receiving_facility_id,
            InventoryRecord.quantity_on_hand > 0,
        )
    ).scalars().all()

    records_by_facility: dict[int, list[InventoryRecord]] = {}
    for rec in candidate_records:
        if rec.facility and rec.facility.is_active:
            records_by_facility.setdefault(rec.facility_id, []).append(rec)

    # Account for existing PENDING_APPROVAL outbound transfer requests so the same unreserved surplus is not double-allocated
    pending_outbound = db.execute(
        select(
            TransferRequest.source_facility_id,
            TransferRequest.batch_id,
            TransferRequest.quantity_requested,
        ).where(
            TransferRequest.medicine_id == medicine_id,
            TransferRequest.status == "PENDING_APPROVAL",
        )
    ).all()
    pending_by_fac_batch: dict[tuple[int, Optional[int]], int] = {}
    for src_id, b_id, p_qty in pending_outbound:
        pending_by_fac_batch[(src_id, b_id)] = pending_by_fac_batch.get((src_id, b_id), 0) + p_qty

    recommended_sources: list[dict] = []
    rejected_sources: list[dict] = []

    for src_fac_id, recs in sorted(records_by_facility.items()):
        src_fac = recs[0].facility
        rejection_reasons: list[str] = []

        if not has_handling_courier:
            rejection_reasons.append(
                f"No available courier certified for {medicine.storage_requirement} handling."
            )

        # Partition records into verified transferable vs excluded
        valid_records: list[InventoryRecord] = []
        excluded_units = 0
        excluded_details: list[str] = []

        for rec in recs:
            batch = rec.batch
            if batch is None or not batch.is_valid:
                excluded_units += rec.quantity_on_hand
                excluded_details.append(f"Batch {batch.batch_number if batch else '?'} invalid")
                continue
            days_to_exp = (batch.expiry_date - today).days
            if days_to_exp <= 0:
                excluded_units += rec.quantity_on_hand
                excluded_details.append(f"Batch {batch.batch_number} expired")
                continue
            if rec.verification_status != VerificationStatus.VERIFIED or not rec.is_transferable_confirmed:
                excluded_units += rec.quantity_on_hand
                excluded_details.append(f"Batch {batch.batch_number} status={rec.verification_status}")
                continue
            age_days = (now - _ensure_aware_utc(rec.last_verified_at)).days
            if age_days >= settings.stale_inventory_days:
                excluded_units += rec.quantity_on_hand
                excluded_details.append(f"Batch {batch.batch_number} stale ({age_days}d)")
                continue

            # Shelf-life & receiver consumption check
            if days_to_exp < medicine.min_shelf_life_days_for_transfer:
                # Only allow near-expiry batch if receiver has active consumption and can absorb before expiry
                recv_rate = receiver_pred["avg_daily_consumption"]
                if recv_rate <= 0 or days_to_exp < 7:
                    excluded_units += rec.quantity_on_hand
                    excluded_details.append(
                        f"Batch {batch.batch_number} shelf-life {days_to_exp}d below minimum {medicine.min_shelf_life_days_for_transfer}d"
                    )
                    continue
                max_absorbable = int(recv_rate * max(0, days_to_exp - 1) * 0.9)
                if max_absorbable <= 0:
                    excluded_units += rec.quantity_on_hand
                    excluded_details.append(
                        f"Batch {batch.batch_number} cannot be consumed by receiver before expiry ({days_to_exp}d)"
                    )
                    continue

            pending_held = pending_by_fac_batch.get((src_fac_id, rec.batch_id), 0)
            usable = max(0, rec.quantity_on_hand - rec.reserved_quantity - rec.quarantined_quantity - pending_held)
            if usable > 0:
                valid_records.append(rec)

        confirmed_available = sum(
            max(
                0,
                r.quantity_on_hand
                - r.reserved_quantity
                - r.quarantined_quantity
                - pending_by_fac_batch.get((src_fac_id, r.batch_id), 0),
            )
            for r in valid_records
        )
        if confirmed_available <= 0:
            reason_msg = (
                f"No confirmed transferable stock ({excluded_units} units excluded: {', '.join(excluded_details)})."
                if excluded_details
                else "Zero available stock."
            )
            rejected_sources.append(
                {
                    "source_facility_id": src_fac.id,
                    "source_facility_code": src_fac.facility_code,
                    "source_facility_name": src_fac.name,
                    "confirmed_available": 0,
                    "excluded_unverified_units": excluded_units,
                    "rejection_reason": reason_msg,
                }
            )
            continue

        # Protect supplier safety stock + predicted demand over supplier lead time
        src_stats = _stats_from_dated_rows(
            batch_context.consumption_by_pair.get((src_fac.id, medicine_id), []),
            today=today,
        )
        src_pos = [
            po
            for po in batch_context.proc_orders_by_pair.get((src_fac.id, medicine_id), [])
            if po.status in ("ORDERED", "IN_TRANSIT", "PARTIALLY_FULFILLED")
        ]
        if src_pos and src_pos[0].supplier_id in batch_context.suppliers_by_id:
            src_lead_time = max(
                1, batch_context.suppliers_by_id[src_pos[0].supplier_id].average_lead_time_days
            )
        elif medicine.storage_requirement == "COLD_CHAIN":
            src_lead_time = batch_context.min_lead_cold_chain or DEFAULT_LEAD_TIME_DAYS
        else:
            src_lead_time = batch_context.min_lead_ambient or DEFAULT_LEAD_TIME_DAYS
        src_safety_stock = max(r.safety_stock_level for r in valid_records)
        src_lead_time_demand = int(math.ceil(src_stats.avg_daily_consumption * src_lead_time))
        protected_reserve = src_safety_stock + src_lead_time_demand
        safe_surplus = max(0, confirmed_available - protected_reserve)

        if safe_surplus <= 0:
            rejected_sources.append(
                {
                    "source_facility_id": src_fac.id,
                    "source_facility_code": src_fac.facility_code,
                    "source_facility_name": src_fac.name,
                    "confirmed_available": confirmed_available,
                    "excluded_unverified_units": excluded_units,
                    "rejection_reason": (
                        f"Insufficient surplus: confirmed stock ({confirmed_available}) does not exceed "
                        f"protected reserve ({protected_reserve} = safety stock {src_safety_stock} + "
                        f"{src_lead_time}-day demand {src_lead_time_demand})."
                    ),
                }
            )
            continue

        if rejection_reasons:
            rejected_sources.append(
                {
                    "source_facility_id": src_fac.id,
                    "source_facility_code": src_fac.facility_code,
                    "source_facility_name": src_fac.name,
                    "confirmed_available": confirmed_available,
                    "excluded_unverified_units": excluded_units,
                    "rejection_reason": "; ".join(rejection_reasons),
                }
            )
            continue

        # Select FEFO batch (earliest valid expiry date with transferable units)
        valid_records.sort(key=lambda r: (r.batch.expiry_date, r.id))
        chosen_rec = valid_records[0]
        chosen_batch_avail = max(
            0,
            chosen_rec.quantity_on_hand
            - chosen_rec.reserved_quantity
            - chosen_rec.quarantined_quantity
            - pending_by_fac_batch.get((src_fac_id, chosen_rec.batch_id), 0),
        )
        chosen_days_to_exp = (chosen_rec.batch.expiry_date - today).days
        recv_consumable_cap = (
            int(receiver_pred["avg_daily_consumption"] * max(0, chosen_days_to_exp - 1) * 0.9)
            if chosen_days_to_exp < medicine.min_shelf_life_days_for_transfer and receiver_pred["avg_daily_consumption"] > 0
            else chosen_batch_avail
        )
        transfer_qty = min(target_needed, safe_surplus, chosen_batch_avail, recv_consumable_cap)
        if transfer_qty <= 0:
            continue

        # Check courier capacity
        cap_couriers = [c for c in eligible_couriers if c.max_capacity_units >= transfer_qty]
        if not cap_couriers:
            max_cap = max((c.max_capacity_units for c in eligible_couriers), default=0)
            transfer_qty = min(transfer_qty, max_cap)
            if transfer_qty <= 0:
                rejected_sources.append(
                    {
                        "source_facility_id": src_fac.id,
                        "source_facility_code": src_fac.facility_code,
                        "source_facility_name": src_fac.name,
                        "confirmed_available": confirmed_available,
                        "excluded_unverified_units": excluded_units,
                        "rejection_reason": "No available courier meets minimum capacity requirement.",
                    }
                )
                continue

        distance_km = haversine_km(src_fac.latitude, src_fac.longitude, receiver.latitude, receiver.longitude)
        travel_minutes = estimate_travel_minutes(distance_km)
        transport_cost = round(
            BASE_DISPATCH_COST_INR
            + (distance_km * PER_KM_TRANSPORT_COST_INR)
            + (COLD_CHAIN_SURCHARGE_INR if medicine.storage_requirement == "COLD_CHAIN" else 0.0),
            2,
        )

        # Transparent multi-criteria feasibility score [0..100]
        coverage_score = min(1.0, transfer_qty / target_needed) * 40.0
        remaining_after = confirmed_available - transfer_qty
        margin_ratio = (remaining_after - protected_reserve) / max(1, protected_reserve)
        safety_margin_score = min(1.0, max(0.2, margin_ratio + 0.5)) * 25.0
        distance_score = max(0.0, 1.0 - (distance_km / 60.0)) * 20.0
        days_to_exp = (chosen_rec.batch.expiry_date - today).days
        fefo_bonus = 15.0 if days_to_exp <= 60 else (8.0 if days_to_exp <= 120 else 4.0)
        feasibility_score = round(coverage_score + safety_margin_score + distance_score + fefo_bonus, 1)

        risk_to_supplier = "NONE" if remaining_after >= protected_reserve * 1.25 else "LOW"

        reason = (
            f"Verified surplus of {safe_surplus} {medicine.unit} after protecting {protected_reserve} units "
            f"(safety stock {src_safety_stock} + {src_lead_time}d demand {src_lead_time_demand}). "
            f"FEFO batch {chosen_rec.batch.batch_number} expires in {days_to_exp} days; "
            f"distance {distance_km} km (~{travel_minutes} min)."
        )

        recommended_sources.append(
            {
                "source_facility_id": src_fac.id,
                "source_facility_code": src_fac.facility_code,
                "source_facility_name": src_fac.name,
                "recommended_batch_id": chosen_rec.batch_id,
                "recommended_batch_number": chosen_rec.batch.batch_number,
                "batch_expiry_date": chosen_rec.batch.expiry_date,
                "days_to_expiry": days_to_exp,
                "recommended_quantity": transfer_qty,
                "source_confirmed_available_before": confirmed_available,
                "source_protected_reserve": protected_reserve,
                "source_remaining_after_transfer": remaining_after,
                "excluded_unverified_units": excluded_units,
                "risk_to_supplier": risk_to_supplier,
                "distance_km": distance_km,
                "estimated_travel_minutes": travel_minutes,
                "estimated_transport_cost_inr": transport_cost,
                "feasibility_score": feasibility_score,
                "reason_for_recommendation": reason,
            }
        )

    recommended_sources.sort(key=lambda s: (-s["feasibility_score"], s["distance_km"]))

    return {
        "receiving_facility_id": receiver.id,
        "receiving_facility_code": receiver.facility_code,
        "receiving_facility_name": receiver.name,
        "medicine_id": medicine.id,
        "medicine_code": medicine.medicine_code,
        "medicine_name": medicine.name,
        "unit": medicine.unit,
        "storage_requirement": medicine.storage_requirement,
        "receiving_risk_category": receiver_pred["risk_category"],
        "receiving_confirmed_stock": receiver_pred["confirmed_available_quantity"],
        "target_quantity": target_needed,
        "transfer_feasible": len(recommended_sources) > 0,
        "blocking_reason": None if recommended_sources else "No eligible facility has safe verified surplus.",
        "recommended_sources": recommended_sources,
        "rejected_sources": rejected_sources,
    }
