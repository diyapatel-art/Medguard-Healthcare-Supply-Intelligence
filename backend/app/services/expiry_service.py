"""Phase 2: Batch-level Expiry and FEFO (First Expiry, First Out) Intelligence."""

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Optional
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models.facility import HealthcareFacility
from app.models.inventory import ConsumptionHistory, InventoryRecord
from app.services.geo_utils import estimate_travel_minutes, haversine_km
from app.services.truth_engine import VerificationStatus, _ensure_aware_utc


def analyze_expiry_and_fefo(
    db: Session,
    *,
    facility_id: Optional[int] = None,
    medicine_id: Optional[int] = None,
    horizon_days: int = 90,
    reference_now: Optional[datetime] = None,
) -> list[dict]:
    """Analyze batch expiry risks, FEFO order, and safe transfer feasibility."""
    now = _ensure_aware_utc(reference_now or datetime.now(timezone.utc))
    today = now.date()

    stmt = (
        select(InventoryRecord)
        .options(
            joinedload(InventoryRecord.facility),
            joinedload(InventoryRecord.medicine),
            joinedload(InventoryRecord.batch),
        )
        .where(InventoryRecord.quantity_on_hand > 0)
    )
    if facility_id is not None:
        stmt = stmt.where(InventoryRecord.facility_id == facility_id)
    if medicine_id is not None:
        stmt = stmt.where(InventoryRecord.medicine_id == medicine_id)

    records = db.execute(stmt).scalars().all()

    # Prefetch active facilities and 30-day consumption totals in bulk to avoid N+1 per-facility queries
    all_facilities = db.execute(
        select(HealthcareFacility).where(HealthcareFacility.is_active.is_(True))
    ).scalars().all()
    cutoff = today - timedelta(days=30)
    cons_stmt = select(
        ConsumptionHistory.facility_id,
        ConsumptionHistory.medicine_id,
        ConsumptionHistory.quantity_consumed,
    ).where(
        ConsumptionHistory.usage_date >= cutoff,
        ConsumptionHistory.usage_date <= today,
    )
    if medicine_id is not None:
        cons_stmt = cons_stmt.where(ConsumptionHistory.medicine_id == medicine_id)
    cons_grouped: dict[tuple[int, int], list[int]] = defaultdict(list)
    for fid, mid, qty in db.execute(cons_stmt).all():
        cons_grouped[(fid, mid)].append(qty)

    consumption_cache: dict[tuple[int, int], float] = {
        k: round(sum(vals) / len(vals), 2) for k, vals in cons_grouped.items() if vals
    }

    def _daily_rate(fid: int, mid: int) -> float:
        return consumption_cache.get((fid, mid), 0.0)

    # Group valid, unexpired records by (facility_id, medicine_id) for FEFO ranking
    fefo_groups: dict[tuple[int, int], list[InventoryRecord]] = defaultdict(list)
    for rec in records:
        if rec.batch and rec.batch.is_valid and rec.batch.expiry_date > today:
            fefo_groups[(rec.facility_id, rec.medicine_id)].append(rec)

    fefo_ranks: dict[int, int] = {}
    for _key, group in fefo_groups.items():
        group.sort(key=lambda r: (r.batch.expiry_date, r.id))
        for idx, rec in enumerate(group, start=1):
            fefo_ranks[rec.id] = idx

    reports: list[dict] = []
    for rec in records:
        batch = rec.batch
        med = rec.medicine
        fac = rec.facility
        if batch is None or not batch.is_valid:
            # Invalid batches are handled by Truth Engine and must never be transferred
            continue

        days_to_expiry = (batch.expiry_date - today).days
        is_expired = days_to_expiry <= 0
        available_units = max(0, rec.quantity_on_hand - rec.reserved_quantity - rec.quarantined_quantity)
        daily_rate = _daily_rate(fac.id, med.id)

        if is_expired:
            expected_consumption = 0.0
            projected_unused = rec.quantity_on_hand
            risk_level = "EXPIRED"
        else:
            expected_consumption = round(daily_rate * days_to_expiry, 1)
            projected_unused = max(0, available_units - int(expected_consumption))
            if days_to_expiry <= 30 and (projected_unused > 0 or days_to_expiry <= 14):
                risk_level = "CRITICAL"
            elif days_to_expiry <= 60 and projected_unused > 0:
                risk_level = "HIGH"
            elif days_to_expiry <= horizon_days and projected_unused > 0:
                risk_level = "MODERATE"
            else:
                risk_level = "LOW"

        # Evaluate safe transfer feasibility for at-risk unexpired surplus
        transfer_feasible = False
        transfer_recommendations: list[dict] = []
        transfer_rejection_reasons: list[str] = []

        if is_expired:
            transfer_rejection_reasons.append("Batch is already expired and must be quarantined/disposed.")
        elif rec.verification_status != VerificationStatus.VERIFIED or not rec.is_transferable_confirmed:
            transfer_rejection_reasons.append(
                f"Inventory status is '{rec.verification_status}' (not confirmed transferable by Truth Engine)."
            )
        elif projected_unused <= 0:
            transfer_rejection_reasons.append("Expected local consumption will exhaust this batch before expiry.")
        else:
            # Keep local consumption coverage + safety buffer if possible, only transfer excess at-risk stock
            safe_surplus = max(0, min(projected_unused, available_units - rec.safety_stock_level))
            if safe_surplus <= 0:
                transfer_rejection_reasons.append(
                    "Excess cannot be transferred without breaching local safety stock."
                )
            elif days_to_expiry < med.min_shelf_life_days_for_transfer:
                # Still check if a high-demand facility can consume it safely before expiry (minimum 7 days buffer)
                if days_to_expiry < 7:
                    transfer_rejection_reasons.append(
                        f"Remaining shelf life ({days_to_expiry} days) is too short for safe last-mile transfer."
                    )

            if safe_surplus > 0 and days_to_expiry >= 7:
                for target in all_facilities:
                    if target.id == fac.id:
                        continue
                    if med.storage_requirement == "COLD_CHAIN" and not target.cold_chain_capable:
                        continue
                    target_rate = _daily_rate(target.id, med.id)
                    if target_rate <= 0:
                        continue
                    dist_km = haversine_km(fac.latitude, fac.longitude, target.latitude, target.longitude)
                    travel_min = estimate_travel_minutes(dist_km)
                    transit_days = 1
                    usable_days = max(0, days_to_expiry - transit_days)
                    max_consumable_at_target = int(target_rate * usable_days)
                    # Only recommend transferring what target can safely consume before expiry (with 20% safety margin)
                    safe_absorbable = int(max_consumable_at_target * 0.8)
                    rec_qty = min(safe_surplus, safe_absorbable)
                    if rec_qty >= 10:
                        transfer_feasible = True
                        transfer_recommendations.append(
                            {
                                "target_facility_id": target.id,
                                "target_facility_code": target.facility_code,
                                "target_facility_name": target.name,
                                "recommended_quantity": rec_qty,
                                "target_daily_consumption": target_rate,
                                "target_consumable_before_expiry": max_consumable_at_target,
                                "distance_km": dist_km,
                                "estimated_travel_minutes": travel_min,
                            }
                        )
                if not transfer_recommendations:
                    transfer_rejection_reasons.append(
                        "No eligible receiving facility can consume this batch safely before expiry while meeting storage requirements."
                    )

        transfer_recommendations.sort(key=lambda t: (-t["recommended_quantity"], t["distance_km"]))

        if is_expired:
            action = "Quarantine immediately and initiate expired stock disposal protocol."
        elif transfer_feasible:
            top = transfer_recommendations[0]
            action = (
                f"FEFO Priority #{fefo_ranks.get(rec.id, 1)}: Prioritize local dispensing and consider "
                f"redistributing {top['recommended_quantity']} {med.unit} to {top['target_facility_name']} before expiry."
            )
        elif risk_level in ("CRITICAL", "HIGH"):
            action = (
                f"FEFO Priority #{fefo_ranks.get(rec.id, 1)}: Dispense this batch first locally; "
                f"{projected_unused} {med.unit} at risk of expiry wastage."
            )
        else:
            action = f"FEFO Priority #{fefo_ranks.get(rec.id, 1)}: Normal FEFO rotation."

        reports.append(
            {
                "inventory_record_id": rec.id,
                "facility_id": fac.id,
                "facility_code": fac.facility_code,
                "facility_name": fac.name,
                "medicine_id": med.id,
                "medicine_code": med.medicine_code,
                "medicine_name": med.name,
                "unit": med.unit,
                "storage_requirement": med.storage_requirement,
                "batch_id": batch.id,
                "batch_number": batch.batch_number,
                "expiry_date": batch.expiry_date,
                "days_to_expiry": days_to_expiry,
                "is_expired": is_expired,
                "quantity_on_hand": rec.quantity_on_hand,
                "confirmed_available_quantity": available_units if rec.is_transferable_confirmed else 0,
                "verification_status": rec.verification_status,
                "avg_daily_consumption": daily_rate,
                "expected_consumption_before_expiry": expected_consumption,
                "projected_unused_units_at_expiry": projected_unused,
                "estimated_wastage_value_inr": round(projected_unused * med.unit_cost_inr, 2),
                "expiry_risk_level": risk_level,
                "fefo_priority_rank": fefo_ranks.get(rec.id),
                "transfer_feasible": transfer_feasible,
                "transfer_recommendations": transfer_recommendations,
                "transfer_rejection_reasons": transfer_rejection_reasons,
                "recommended_action": action,
            }
        )

    severity_rank = {"EXPIRED": 0, "CRITICAL": 1, "HIGH": 2, "MODERATE": 3, "LOW": 4}
    reports.sort(
        key=lambda item: (
            severity_rank.get(item["expiry_risk_level"], 9),
            item["days_to_expiry"],
            -item["projected_unused_units_at_expiry"],
        )
    )
    return reports
