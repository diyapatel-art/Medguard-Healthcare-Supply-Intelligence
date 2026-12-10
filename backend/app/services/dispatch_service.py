"""Phase 6: Emergency Medicine Delivery & Courier Dispatch Service.

Implements:
- Authorised transfer request creation with Smart Redistribution validation
- Admin transfer approval with atomic inventory reservation & DeliveryJob creation
- Privacy-preserving courier offer matching (capacity, handling certifications, zone-only preview)
- Atomic courier acceptance preventing double-booking / concurrent acceptance races
- Strict status transitions (OFFERED -> ACCEPTED -> PICKED_UP -> IN_TRANSIT -> DELIVERED)
- Constant-time HMAC-SHA256 OTP handover verification + attempt lockout + inventory settlement
- Cancellation, failure reporting, and reassignment with full DeliveryStatusEvent history
"""

from datetime import datetime, timedelta, timezone
import json
from typing import Optional
import uuid
from sqlalchemy import select, update
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.config import get_settings
from app.core.rbac import AuthenticatedUser, RoleName
from app.core.security import decrypt_otp, encrypt_otp, generate_otp_code, hash_otp, verify_otp
from app.models.facility import HealthcareFacility
from app.models.inventory import InventoryRecord, InventoryTransaction
from app.models.medicine import Medicine
from app.models.operations import (
    CourierProfile,
    DeliveryJob,
    DeliveryStatusEvent,
    TransferApproval,
    TransferRequest,
)
from app.services.audit_service import record_audit_event
from app.services.geo_utils import estimate_travel_minutes, haversine_km
from app.services.redistribution_service import evaluate_redistribution_options
from app.services.stockout_service import _resolve_supplier_lead_time, get_consumption_stats
from app.services.truth_engine import VerificationStatus, compute_record_confirmed_transferable


MAX_OTP_ATTEMPTS = 5


class DispatchDomainError(Exception):
    """Structured exception for transfer and courier dispatch workflows."""

    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _add_delivery_event(
    db: Session,
    *,
    job_id: int,
    actor_user_id: Optional[int],
    event_type: str,
    notes: Optional[str] = None,
) -> None:
    db.add(
        DeliveryStatusEvent(
            delivery_job_id=job_id,
            actor_user_id=actor_user_id,
            event_type=event_type,
            notes=notes,
        )
    )


def _issue_fresh_otp(job: DeliveryJob) -> str:
    settings = get_settings()
    otp = generate_otp_code(6)
    digest, salt = hash_otp(otp)
    job.otp_digest = digest
    job.otp_salt = salt
    job.otp_ciphertext = encrypt_otp(otp)
    job.otp_expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.otp_expire_minutes)
    job.otp_attempts = 0
    return otp


def _ensure_aware_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def create_transfer_request(
    db: Session,
    *,
    source_facility_id: int,
    destination_facility_id: int,
    medicine_id: int,
    quantity_requested: int,
    urgency: str,
    actor: AuthenticatedUser,
) -> TransferRequest:
    """Create a transfer request after validating feasibility via Smart Redistribution Engine."""
    if source_facility_id == destination_facility_id:
        raise DispatchDomainError("Source and destination facilities must be different.", status_code=422)
    if quantity_requested <= 0:
        raise DispatchDomainError("Requested transfer quantity must be positive.", status_code=422)

    if actor.role == RoleName.FACILITY_STAFF and actor.facility_id != destination_facility_id:
        raise DispatchDomainError(
            "Facility staff can only create transfer requests for their own receiving facility.",
            status_code=403,
        )

    redistribution = evaluate_redistribution_options(
        db,
        receiving_facility_id=destination_facility_id,
        medicine_id=medicine_id,
        requested_quantity=quantity_requested,
    )
    if not redistribution["transfer_feasible"]:
        raise DispatchDomainError(
            redistribution.get("blocking_reason") or "Transfer is not feasible under safety and Truth Engine rules.",
            status_code=422,
        )

    matched_source = next(
        (s for s in redistribution["recommended_sources"] if s["source_facility_id"] == source_facility_id),
        None,
    )
    if matched_source is None:
        rejected = next(
            (r for r in redistribution["rejected_sources"] if r["source_facility_id"] == source_facility_id),
            None,
        )
        reason = rejected["rejection_reason"] if rejected else "Selected source facility has no eligible surplus."
        raise DispatchDomainError(f"Source facility rejected: {reason}", status_code=422)

    if quantity_requested > matched_source["recommended_quantity"]:
        raise DispatchDomainError(
            f"Requested quantity ({quantity_requested}) exceeds safe transferable limit "
            f"({matched_source['recommended_quantity']}) for source facility.",
            status_code=422,
        )

    tr = TransferRequest(
        request_code=f"TR-{uuid.uuid4().hex[:8].upper()}",
        source_facility_id=source_facility_id,
        destination_facility_id=destination_facility_id,
        medicine_id=medicine_id,
        batch_id=matched_source["recommended_batch_id"],
        quantity_requested=quantity_requested,
        urgency=urgency,
        status="PENDING_APPROVAL",
        feasibility_score=matched_source["feasibility_score"],
        estimated_distance_km=matched_source["distance_km"],
        estimated_travel_minutes=matched_source["estimated_travel_minutes"],
        rationale=matched_source["reason_for_recommendation"],
        requested_by_user_id=actor.id,
    )
    db.add(tr)
    db.flush()

    record_audit_event(
        db,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action="TRANSFER_REQUEST_CREATED",
        entity_type="transfer_request",
        entity_id=tr.id,
        facility_id=destination_facility_id,
        details={
            "request_code": tr.request_code,
            "source_facility_id": source_facility_id,
            "destination_facility_id": destination_facility_id,
            "medicine_id": medicine_id,
            "quantity_requested": quantity_requested,
        },
    )
    db.commit()
    db.refresh(tr)
    return tr


def review_transfer_request(
    db: Session,
    *,
    transfer_id: int,
    decision: str,
    decision_notes: Optional[str],
    admin_user: AuthenticatedUser,
) -> TransferRequest:
    """Admin approves (reserving stock & creating DeliveryJob) or rejects a TransferRequest."""
    tr = db.execute(
        select(TransferRequest)
        .options(
            joinedload(TransferRequest.source_facility),
            joinedload(TransferRequest.destination_facility),
            joinedload(TransferRequest.medicine),
            joinedload(TransferRequest.delivery_job),
        )
        .where(TransferRequest.id == transfer_id)
        .with_for_update(of=TransferRequest)
    ).scalar_one_or_none()
    if tr is None:
        raise DispatchDomainError("Transfer request not found.", status_code=404)
    if tr.status != "PENDING_APPROVAL":
        raise DispatchDomainError(f"Transfer request is already '{tr.status}'.", status_code=409)

    if decision == "REJECTED":
        tr.status = "REJECTED"
        tr.rejection_reason = decision_notes or "Rejected by administrator."
        db.add(
            TransferApproval(
                transfer_request_id=tr.id,
                approved_by_user_id=admin_user.id,
                decision="REJECTED",
                decision_notes=tr.rejection_reason,
            )
        )
        record_audit_event(
            db,
            actor_user_id=admin_user.id,
            actor_role=admin_user.role,
            action="TRANSFER_REQUEST_REJECTED",
            entity_type="transfer_request",
            entity_id=tr.id,
            facility_id=tr.destination_facility_id,
            details={"reason": tr.rejection_reason},
        )
        db.commit()
        db.refresh(tr)
        return tr

    # Re-validate source stock atomically before reserving (including staleness, expiry, and protected reserve)
    if tr.batch_id is None:
        raise DispatchDomainError("Transfer request lacks a verified batch assignment.", status_code=422)

    settings = get_settings()
    now = datetime.now(timezone.utc)
    today = now.date()

    src_med_records = db.execute(
        select(InventoryRecord)
        .options(joinedload(InventoryRecord.batch))
        .where(
            InventoryRecord.facility_id == tr.source_facility_id,
            InventoryRecord.medicine_id == tr.medicine_id,
        )
        .order_by(InventoryRecord.id)
        .with_for_update(of=InventoryRecord)
    ).scalars().all()

    src_record = next((r for r in src_med_records if r.batch_id == tr.batch_id), None)

    if (
        src_record is None
        or not src_record.is_transferable_confirmed
        or src_record.verification_status != VerificationStatus.VERIFIED
        or src_record.batch is None
        or not src_record.batch.is_valid
    ):
        raise DispatchDomainError(
            "Source inventory record is no longer Truth-Engine-verified for transfer.",
            status_code=409,
        )

    if src_record.batch.expiry_date <= today:
        raise DispatchDomainError(
            "Source inventory batch has expired and cannot be approved for transfer.",
            status_code=409,
        )

    age_days = (now - _ensure_aware_utc(src_record.last_verified_at)).days
    if age_days >= settings.stale_inventory_days:
        raise DispatchDomainError(
            f"Source inventory record verification is stale ({age_days}d old); physical recount required.",
            status_code=409,
        )

    available_now = src_record.quantity_on_hand - src_record.reserved_quantity - src_record.quarantined_quantity
    if available_now < tr.quantity_requested:
        raise DispatchDomainError(
            f"Insufficient unreserved stock at source ({available_now} < {tr.quantity_requested}).",
            status_code=409,
        )

    # Enforce donor protected reserve invariant (safety_stock + lead_time_demand) atomically across all confirmed stock
    import math
    confirmed_records = [
        r for r in src_med_records if compute_record_confirmed_transferable(r, reference_now=now, reference_today=today) > 0
    ]
    total_confirmed_now = sum(
        compute_record_confirmed_transferable(r, reference_now=now, reference_today=today) for r in confirmed_records
    )
    this_record_avail = compute_record_confirmed_transferable(src_record, reference_now=now, reference_today=today)
    other_confirmed_now = max(0, total_confirmed_now - this_record_avail)

    src_safety_stock = max((r.safety_stock_level for r in confirmed_records), default=src_record.safety_stock_level)
    src_stats = get_consumption_stats(db, tr.source_facility_id, tr.medicine_id, reference_today=today)
    src_lead_time = _resolve_supplier_lead_time(db, tr.source_facility_id, tr.medicine)
    protected_reserve = src_safety_stock + int(math.ceil(src_stats.avg_daily_consumption * src_lead_time))
    if (total_confirmed_now - tr.quantity_requested) < protected_reserve:
        raise DispatchDomainError(
            f"Approval would breach source protected reserve ({total_confirmed_now - tr.quantity_requested} < {protected_reserve}).",
            status_code=409,
        )

    # Atomically claim TransferRequest and reserve outbound stock (prevents TOCTOU races across concurrent threads/processes)
    max_total_reserved = (src_record.quantity_on_hand - src_record.quarantined_quantity) + other_confirmed_now - protected_reserve
    tr_claim = db.execute(
        update(TransferRequest)
        .where(TransferRequest.id == tr.id, TransferRequest.status == "PENDING_APPROVAL")
        .values(status="APPROVED")
    )
    if tr_claim.rowcount != 1:
        db.rollback()
        raise DispatchDomainError("Transfer request was already reviewed concurrently.", status_code=409)

    reserve_claim = db.execute(
        update(InventoryRecord)
        .where(
            InventoryRecord.id == src_record.id,
            InventoryRecord.is_transferable_confirmed.is_(True),
            InventoryRecord.verification_status == VerificationStatus.VERIFIED,
            (InventoryRecord.quantity_on_hand - InventoryRecord.quarantined_quantity - InventoryRecord.reserved_quantity) >= tr.quantity_requested,
            (InventoryRecord.reserved_quantity + tr.quantity_requested) <= max_total_reserved,
        )
        .values(reserved_quantity=InventoryRecord.reserved_quantity + tr.quantity_requested)
    )
    if reserve_claim.rowcount != 1:
        db.rollback()
        raise DispatchDomainError(
            "Concurrent transfer approval exhausted safe transferable surplus or breached protected reserve.",
            status_code=409,
        )
    db.refresh(src_record)
    db.refresh(tr)

    db.add(
        TransferApproval(
            transfer_request_id=tr.id,
            approved_by_user_id=admin_user.id,
            decision="APPROVED",
            decision_notes=decision_notes or "Approved after safety-stock & Truth Engine verification.",
        )
    )

    src_fac = tr.source_facility
    dst_fac = tr.destination_facility
    med = tr.medicine
    dist_km = tr.estimated_distance_km or haversine_km(
        src_fac.latitude, src_fac.longitude, dst_fac.latitude, dst_fac.longitude
    )
    travel_min = tr.estimated_travel_minutes or estimate_travel_minutes(dist_km)

    job = DeliveryJob(
        job_code=f"JOB-{uuid.uuid4().hex[:8].upper()}",
        transfer_request_id=tr.id,
        status="OFFERED",
        requires_cold_chain=(med.storage_requirement == "COLD_CHAIN"),
        requires_controlled_handling=(med.storage_requirement == "CONTROLLED"),
        package_units=tr.quantity_requested,
        estimated_distance_km=dist_km,
        estimated_travel_minutes=travel_min,
        rejected_courier_ids_json="[]",
        reassignment_count=0,
    )
    _issue_fresh_otp(job)
    db.add(job)
    db.flush()

    _add_delivery_event(
        db,
        job_id=job.id,
        actor_user_id=admin_user.id,
        event_type="JOB_OFFERED",
        notes=f"Created delivery job {job.job_code} for transfer {tr.request_code}.",
    )
    record_audit_event(
        db,
        actor_user_id=admin_user.id,
        actor_role=admin_user.role,
        action="TRANSFER_APPROVED_AND_DISPATCHED",
        entity_type="delivery_job",
        entity_id=job.id,
        facility_id=tr.source_facility_id,
        details={
            "transfer_id": tr.id,
            "job_code": job.job_code,
            "reserved_quantity": tr.quantity_requested,
        },
    )
    db.commit()
    db.refresh(tr)
    return tr


def _is_courier_eligible_for_job(courier: CourierProfile, job: DeliveryJob) -> tuple[bool, str]:
    if not courier.is_available:
        return False, "Courier is currently marked unavailable or assigned to an active delivery."
    if job.requires_cold_chain and not courier.cold_chain_certified:
        return False, "Delivery requires cold-chain certification."
    if job.requires_controlled_handling and not courier.controlled_substance_certified:
        return False, "Delivery requires controlled-substance handling certification."
    if courier.max_capacity_units < job.package_units:
        return False, f"Package units ({job.package_units}) exceed courier capacity ({courier.max_capacity_units})."
    rejected_ids = json.loads(job.rejected_courier_ids_json or "[]")
    if courier.id in rejected_ids:
        return False, "Courier previously rejected or cancelled this offer."
    return True, ""


def serialize_job_for_courier(job: DeliveryJob, courier: CourierProfile) -> dict:
    """Privacy-preserving serializer for Courier Portal.

    Before acceptance (OFFERED): reveals only approximate zone, distance, ETA, and handling flags.
    After acceptance (by THIS courier): reveals exact pickup/destination facility names & addresses.
    Never exposes hospital inventories, unrelated facilities, or patient records.
    """
    tr = job.transfer_request
    src = tr.source_facility
    dst = tr.destination_facility
    med = tr.medicine
    is_assigned_to_me = job.assigned_courier_id == courier.id

    base = {
        "id": job.id,
        "job_code": job.job_code,
        "transfer_request_id": tr.id,
        "status": job.status,
        "requires_cold_chain": job.requires_cold_chain,
        "requires_controlled_handling": job.requires_controlled_handling,
        "storage_requirement": med.storage_requirement,
        "medicine_name": med.name,
        "package_units": job.package_units,
        "unit": med.unit,
        "estimated_distance_km": job.estimated_distance_km,
        "estimated_travel_minutes": job.estimated_travel_minutes,
        "pickup_zone": src.region_zone,
        "destination_zone": dst.region_zone,
        "pickup_distance_from_courier_km": haversine_km(
            courier.simulated_latitude, courier.simulated_longitude, src.latitude, src.longitude
        ),
        "reassignment_count": job.reassignment_count,
        "accepted_at": job.accepted_at,
        "picked_up_at": job.picked_up_at,
        "delivered_at": job.delivered_at,
        "created_at": job.created_at,
    }

    if is_assigned_to_me:
        base.update(
            {
                "pickup_facility_name": src.name,
                "pickup_address": src.address_summary,
                "pickup_latitude": src.latitude,
                "pickup_longitude": src.longitude,
                "destination_facility_name": dst.name,
                "destination_address": dst.address_summary,
                "destination_latitude": dst.latitude,
                "destination_longitude": dst.longitude,
                "events": [
                    {
                        "id": ev.id,
                        "event_type": ev.event_type,
                        "notes": ev.notes,
                        "created_at": ev.created_at,
                    }
                    for ev in sorted(job.events, key=lambda e: (e.created_at, e.id))
                ],
            }
        )
    else:
        base.update(
            {
                "pickup_facility_name": None,
                "pickup_address": None,
                "pickup_latitude": None,
                "pickup_longitude": None,
                "destination_facility_name": None,
                "destination_address": None,
                "destination_latitude": None,
                "destination_longitude": None,
                "events": [],
            }
        )
    return base


def list_courier_offers(db: Session, *, courier_user: AuthenticatedUser) -> list[dict]:
    """Return privacy-filtered eligible OFFERED delivery jobs for the authenticated courier."""
    courier = db.execute(
        select(CourierProfile).where(CourierProfile.user_id == courier_user.id)
    ).scalar_one_or_none()
    if courier is None:
        raise DispatchDomainError("Courier profile not found.", status_code=404)
    if not courier.is_available:
        return []

    jobs = db.execute(
        select(DeliveryJob)
        .options(
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.source_facility),
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.destination_facility),
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.medicine),
            selectinload(DeliveryJob.events),
        )
        .where(DeliveryJob.status == "OFFERED", DeliveryJob.assigned_courier_id.is_(None))
        .order_by(DeliveryJob.created_at.desc())
    ).scalars().all()

    eligible_payloads = []
    for job in jobs:
        ok, _ = _is_courier_eligible_for_job(courier, job)
        if ok:
            eligible_payloads.append(serialize_job_for_courier(job, courier))
    eligible_payloads.sort(key=lambda item: item["pickup_distance_from_courier_km"])
    return eligible_payloads


def list_courier_assigned_jobs(db: Session, *, courier_user: AuthenticatedUser) -> list[dict]:
    """Return active and historical jobs assigned to this courier."""
    courier = db.execute(
        select(CourierProfile).where(CourierProfile.user_id == courier_user.id)
    ).scalar_one_or_none()
    if courier is None:
        raise DispatchDomainError("Courier profile not found.", status_code=404)

    jobs = db.execute(
        select(DeliveryJob)
        .options(
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.source_facility),
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.destination_facility),
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.medicine),
            selectinload(DeliveryJob.events),
        )
        .where(DeliveryJob.assigned_courier_id == courier.id)
        .order_by(DeliveryJob.updated_at.desc(), DeliveryJob.id.desc())
    ).scalars().all()
    return [serialize_job_for_courier(job, courier) for job in jobs]


def accept_delivery_offer(db: Session, *, job_id: int, courier_user: AuthenticatedUser) -> dict:
    """Atomically claim an OFFERED delivery job for the authenticated courier."""
    courier = db.execute(
        select(CourierProfile).where(CourierProfile.user_id == courier_user.id)
    ).scalar_one_or_none()
    if courier is None:
        raise DispatchDomainError("Courier profile not found.", status_code=404)

    job = db.execute(
        select(DeliveryJob)
        .options(
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.source_facility),
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.destination_facility),
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.medicine),
            selectinload(DeliveryJob.events),
        )
        .where(DeliveryJob.id == job_id)
    ).scalar_one_or_none()
    if job is None:
        raise DispatchDomainError("Delivery job not found.", status_code=404)

    if job.status != "OFFERED" or job.assigned_courier_id is not None:
        raise DispatchDomainError(
            "Delivery offer has already been claimed or is no longer open.",
            status_code=409,
        )

    eligible, reason = _is_courier_eligible_for_job(courier, job)
    if not eligible:
        raise DispatchDomainError(reason, status_code=403)

    now = datetime.now(timezone.utc)

    # Atomic conditional claim on courier availability
    courier_claim = db.execute(
        update(CourierProfile)
        .where(CourierProfile.id == courier.id, CourierProfile.is_available.is_(True))
        .values(is_available=False)
    )
    if courier_claim.rowcount != 1:
        db.rollback()
        raise DispatchDomainError("Courier already holds an active delivery.", status_code=409)

    # Atomic conditional claim on delivery job (prevents two couriers accepting simultaneously)
    job_claim = db.execute(
        update(DeliveryJob)
        .where(
            DeliveryJob.id == job_id,
            DeliveryJob.status == "OFFERED",
            DeliveryJob.assigned_courier_id.is_(None),
        )
        .values(
            status="ACCEPTED",
            assigned_courier_id=courier.id,
            accepted_at=now,
        )
    )
    if job_claim.rowcount != 1:
        db.rollback()
        raise DispatchDomainError(
            "Delivery offer was claimed concurrently by another courier.",
            status_code=409,
        )

    db.execute(
        update(TransferRequest)
        .where(TransferRequest.id == job.transfer_request_id)
        .values(status="DISPATCHED")
    )
    _add_delivery_event(
        db,
        job_id=job_id,
        actor_user_id=courier_user.id,
        event_type="ACCEPTED",
        notes=f"Accepted by courier {courier.courier_code}.",
    )
    record_audit_event(
        db,
        actor_user_id=courier_user.id,
        actor_role=courier_user.role,
        action="DELIVERY_OFFER_ACCEPTED",
        entity_type="delivery_job",
        entity_id=job_id,
        details={"courier_code": courier.courier_code},
    )
    db.commit()

    db.expire_all()
    refreshed_job = db.execute(
        select(DeliveryJob)
        .options(
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.source_facility),
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.destination_facility),
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.medicine),
            selectinload(DeliveryJob.events),
        )
        .where(DeliveryJob.id == job_id)
    ).scalar_one()
    refreshed_courier = db.execute(select(CourierProfile).where(CourierProfile.id == courier.id)).scalar_one()
    return serialize_job_for_courier(refreshed_job, refreshed_courier)


def reject_delivery_offer(
    db: Session,
    *,
    job_id: int,
    reason: Optional[str],
    courier_user: AuthenticatedUser,
) -> dict:
    """Courier rejects an open OFFERED delivery job without affecting other couriers."""
    courier = db.execute(select(CourierProfile).where(CourierProfile.user_id == courier_user.id)).scalar_one_or_none()
    if courier is None:
        raise DispatchDomainError("Courier profile not found.", status_code=404)

    job = db.execute(select(DeliveryJob).where(DeliveryJob.id == job_id)).scalar_one_or_none()
    if job is None:
        raise DispatchDomainError("Delivery job not found.", status_code=404)
    if job.status != "OFFERED":
        raise DispatchDomainError("Only OFFERED jobs can be rejected by a courier.", status_code=409)

    rejected = json.loads(job.rejected_courier_ids_json or "[]")
    if courier.id not in rejected:
        rejected.append(courier.id)
        job.rejected_courier_ids_json = json.dumps(rejected)

    _add_delivery_event(
        db,
        job_id=job.id,
        actor_user_id=courier_user.id,
        event_type="OFFER_REJECTED",
        notes=reason or f"Rejected by courier {courier.courier_code}.",
    )
    record_audit_event(
        db,
        actor_user_id=courier_user.id,
        actor_role=courier_user.role,
        action="DELIVERY_OFFER_REJECTED",
        entity_type="delivery_job",
        entity_id=job.id,
        details={"courier_code": courier.courier_code, "reason": reason},
    )
    db.commit()
    return {"job_id": job.id, "status": job.status, "rejected_by_courier": courier.courier_code}


def _get_assigned_job_for_courier(db: Session, job_id: int, courier_user: AuthenticatedUser) -> tuple[DeliveryJob, CourierProfile]:
    courier = db.execute(select(CourierProfile).where(CourierProfile.user_id == courier_user.id)).scalar_one_or_none()
    if courier is None:
        raise DispatchDomainError("Courier profile not found.", status_code=404)
    job = db.execute(
        select(DeliveryJob)
        .options(
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.source_facility),
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.destination_facility),
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.medicine),
            selectinload(DeliveryJob.events),
        )
        .where(DeliveryJob.id == job_id)
    ).scalar_one_or_none()
    if job is None:
        raise DispatchDomainError("Delivery job not found.", status_code=404)
    if job.assigned_courier_id != courier.id:
        raise DispatchDomainError("Access denied: you are not assigned to this delivery job.", status_code=403)
    return job, courier


def transition_courier_status(
    db: Session,
    *,
    job_id: int,
    target_status: str,
    notes: Optional[str],
    courier_user: AuthenticatedUser,
) -> dict:
    """Enforce valid courier status transitions: ACCEPTED -> PICKED_UP -> IN_TRANSIT."""
    job, courier = _get_assigned_job_for_courier(db, job_id, courier_user)
    now = datetime.now(timezone.utc)

    valid_transitions = {
        "PICKED_UP": "ACCEPTED",
        "IN_TRANSIT": "PICKED_UP",
    }
    expected_current = valid_transitions.get(target_status)
    if expected_current is None or job.status != expected_current:
        raise DispatchDomainError(
            f"Invalid status transition from '{job.status}' to '{target_status}'.",
            status_code=409,
        )

    job.status = target_status
    if target_status == "PICKED_UP":
        job.picked_up_at = now
        job.transfer_request.status = "PICKED_UP"
    elif target_status == "IN_TRANSIT":
        job.transfer_request.status = "IN_TRANSIT"

    _add_delivery_event(
        db,
        job_id=job.id,
        actor_user_id=courier_user.id,
        event_type=target_status,
        notes=notes or f"Courier updated status to {target_status}.",
    )
    record_audit_event(
        db,
        actor_user_id=courier_user.id,
        actor_role=courier_user.role,
        action=f"DELIVERY_STATUS_{target_status}",
        entity_type="delivery_job",
        entity_id=job.id,
        details={"courier_code": courier.courier_code},
    )
    db.commit()
    db.refresh(job)
    return serialize_job_for_courier(job, courier)


def get_handover_otp_for_receiver(
    db: Session,
    *,
    transfer_id: int,
    actor: AuthenticatedUser,
) -> dict:
    """Reveal handover OTP ONLY to receiving facility staff or Admin."""
    tr = db.execute(
        select(TransferRequest)
        .options(joinedload(TransferRequest.delivery_job))
        .where(TransferRequest.id == transfer_id)
    ).scalar_one_or_none()
    if tr is None or tr.delivery_job is None:
        raise DispatchDomainError("Delivery job not found for transfer.", status_code=404)

    if actor.role == RoleName.COURIER:
        raise DispatchDomainError("Couriers are not authorised to retrieve handover OTPs.", status_code=403)
    if actor.role == RoleName.FACILITY_STAFF and actor.facility_id != tr.destination_facility_id:
        raise DispatchDomainError(
            "Only the receiving facility or an administrator may view the handover OTP.",
            status_code=403,
        )

    job = tr.delivery_job
    if not job.otp_ciphertext:
        raise DispatchDomainError("No active handover OTP found.", status_code=409)

    otp_code = decrypt_otp(job.otp_ciphertext)
    record_audit_event(
        db,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action="HANDOVER_OTP_VIEWED",
        entity_type="delivery_job",
        entity_id=job.id,
        facility_id=tr.destination_facility_id,
    )
    db.commit()
    return {
        "transfer_request_id": tr.id,
        "delivery_job_id": job.id,
        "job_code": job.job_code,
        "handover_otp": otp_code,
        "status": job.status,
    }


def confirm_delivery_with_otp(
    db: Session,
    *,
    job_id: int,
    otp_code: str,
    actor: AuthenticatedUser,
) -> dict:
    """Verify OTP and atomically settle transfer inventory from source to destination."""
    job = db.execute(
        select(DeliveryJob)
        .options(
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.source_facility),
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.destination_facility),
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.medicine),
            joinedload(DeliveryJob.assigned_courier),
            selectinload(DeliveryJob.events),
        )
        .where(DeliveryJob.id == job_id)
        .with_for_update(of=DeliveryJob)
    ).scalar_one_or_none()
    if job is None:
        raise DispatchDomainError("Delivery job not found.", status_code=404)

    tr = job.transfer_request

    # Enforce who can confirm handover: assigned courier OR receiving facility staff OR admin
    if actor.role == RoleName.COURIER:
        if job.assigned_courier is None or job.assigned_courier.user_id != actor.id:
            raise DispatchDomainError("Access denied: you are not assigned to this delivery.", status_code=403)
    elif actor.role == RoleName.FACILITY_STAFF:
        if actor.facility_id != tr.destination_facility_id:
            raise DispatchDomainError(
                "Only the receiving facility may confirm this handover.",
                status_code=403,
            )

    if job.status not in ("PICKED_UP", "IN_TRANSIT"):
        raise DispatchDomainError(
            f"Delivery cannot be confirmed in status '{job.status}'. Must be PICKED_UP or IN_TRANSIT.",
            status_code=409,
        )

    if job.otp_attempts >= MAX_OTP_ATTEMPTS:
        raise DispatchDomainError(
            "Maximum OTP verification attempts exceeded. Request an administrator to reassign or refresh OTP.",
            status_code=423,
        )

    now = datetime.now(timezone.utc)
    if job.otp_expires_at is None or now > _ensure_aware_utc(job.otp_expires_at):
        _add_delivery_event(
            db,
            job_id=job.id,
            actor_user_id=actor.id,
            event_type="OTP_EXPIRED",
            notes="Handover OTP verification rejected because OTP has expired.",
        )
        record_audit_event(
            db,
            actor_user_id=actor.id,
            actor_role=actor.role,
            action="DELIVERY_OTP_EXPIRED",
            entity_type="delivery_job",
            entity_id=job.id,
            facility_id=tr.destination_facility_id,
            outcome="DENIED",
        )
        db.commit()
        raise DispatchDomainError(
            "Handover OTP has expired. Request an administrator to reassign or refresh OTP.",
            status_code=410,
        )

    if not job.otp_digest or not job.otp_salt or not verify_otp(otp_code.strip(), job.otp_digest, job.otp_salt):
        upd_res = db.execute(
            update(DeliveryJob)
            .where(
                DeliveryJob.id == job.id,
                DeliveryJob.otp_attempts < MAX_OTP_ATTEMPTS,
            )
            .values(otp_attempts=DeliveryJob.otp_attempts + 1)
        )
        db.flush()
        db.refresh(job)
        if upd_res.rowcount == 0:
            raise DispatchDomainError(
                "Maximum OTP verification attempts exceeded. Request an administrator to reassign or refresh OTP.",
                status_code=423,
            )
        _add_delivery_event(
            db,
            job_id=job.id,
            actor_user_id=actor.id,
            event_type="OTP_VERIFICATION_FAILED",
            notes=f"Invalid OTP attempt #{job.otp_attempts}.",
        )
        record_audit_event(
            db,
            actor_user_id=actor.id,
            actor_role=actor.role,
            action="DELIVERY_OTP_FAILED",
            entity_type="delivery_job",
            entity_id=job.id,
            facility_id=tr.destination_facility_id,
            outcome="DENIED",
            details={"attempt": job.otp_attempts},
        )
        db.commit()
        raise DispatchDomainError("Invalid handover OTP.", status_code=400)

    # OTP verified! Perform atomic inventory settlement
    qty = tr.quantity_requested
    src_rec = db.execute(
        select(InventoryRecord)
        .where(
            InventoryRecord.facility_id == tr.source_facility_id,
            InventoryRecord.batch_id == tr.batch_id,
        )
        .with_for_update()
    ).scalar_one()

    if src_rec.quantity_on_hand < qty or src_rec.reserved_quantity < qty:
        raise DispatchDomainError("Source stock reservation inconsistency detected.", status_code=409)

    src_prev = src_rec.quantity_on_hand
    src_rec.quantity_on_hand -= qty
    src_rec.reserved_quantity -= qty
    db.add(
        InventoryTransaction(
            transaction_ref=f"XFER-OUT-{tr.request_code}",
            inventory_record_id=src_rec.id,
            facility_id=tr.source_facility_id,
            medicine_id=tr.medicine_id,
            batch_id=tr.batch_id,
            transaction_type="TRANSFER_OUT",
            quantity_delta=-qty,
            previous_quantity=src_prev,
            new_quantity=src_rec.quantity_on_hand,
            has_supporting_document=True,
            reference_note=f"Completed transfer {tr.request_code} via {job.job_code}",
            created_by_user_id=actor.id,
        )
    )

    dst_rec = db.execute(
        select(InventoryRecord)
        .where(
            InventoryRecord.facility_id == tr.destination_facility_id,
            InventoryRecord.batch_id == tr.batch_id,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if dst_rec is None:
        dst_rec = InventoryRecord(
            facility_id=tr.destination_facility_id,
            medicine_id=tr.medicine_id,
            batch_id=tr.batch_id,
            quantity_on_hand=0,
            reserved_quantity=0,
            safety_stock_level=50,
            last_verified_at=now,
            verification_status=VerificationStatus.VERIFIED,
            is_transferable_confirmed=True,
        )
        db.add(dst_rec)
        db.flush()

    dst_prev = dst_rec.quantity_on_hand
    dst_rec.quantity_on_hand += qty
    dst_rec.last_verified_at = now
    dst_rec.verification_status = VerificationStatus.VERIFIED
    dst_rec.is_transferable_confirmed = True
    db.add(
        InventoryTransaction(
            transaction_ref=f"XFER-IN-{tr.request_code}",
            inventory_record_id=dst_rec.id,
            facility_id=tr.destination_facility_id,
            medicine_id=tr.medicine_id,
            batch_id=tr.batch_id,
            transaction_type="TRANSFER_IN",
            quantity_delta=qty,
            previous_quantity=dst_prev,
            new_quantity=dst_rec.quantity_on_hand,
            has_supporting_document=True,
            reference_note=f"Received transfer {tr.request_code} via {job.job_code}",
            created_by_user_id=actor.id,
        )
    )

    job.status = "DELIVERED"
    job.delivered_at = now
    job.otp_digest = None
    job.otp_salt = None
    job.otp_ciphertext = None
    tr.status = "COMPLETED"
    if job.assigned_courier is not None:
        job.assigned_courier.is_available = True

    _add_delivery_event(
        db,
        job_id=job.id,
        actor_user_id=actor.id,
        event_type="DELIVERED_OTP_VERIFIED",
        notes=f"Handover confirmed via OTP; {qty} units settled into {tr.destination_facility.facility_code}.",
    )
    record_audit_event(
        db,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action="DELIVERY_COMPLETED_OTP",
        entity_type="delivery_job",
        entity_id=job.id,
        facility_id=tr.destination_facility_id,
        details={
            "transfer_code": tr.request_code,
            "quantity": qty,
            "source_new_qty": src_rec.quantity_on_hand,
            "destination_new_qty": dst_rec.quantity_on_hand,
        },
    )
    db.commit()
    return {
        "job_id": job.id,
        "job_code": job.job_code,
        "transfer_request_id": tr.id,
        "status": job.status,
        "delivered_at": job.delivered_at,
        "quantity_settled": qty,
    }


def cancel_or_release_delivery(
    db: Session,
    *,
    job_id: int,
    reason: str,
    actor: AuthenticatedUser,
) -> dict:
    """Handle courier pre-pickup cancellation (re-offers job) or admin full cancellation."""
    job = db.execute(
        select(DeliveryJob)
        .options(
            joinedload(DeliveryJob.transfer_request),
            joinedload(DeliveryJob.assigned_courier),
        )
        .where(DeliveryJob.id == job_id)
        .with_for_update(of=DeliveryJob)
    ).scalar_one_or_none()
    if job is None:
        raise DispatchDomainError("Delivery job not found.", status_code=404)

    tr = job.transfer_request

    if actor.role == RoleName.COURIER:
        if job.assigned_courier is None or job.assigned_courier.user_id != actor.id:
            raise DispatchDomainError("You are not assigned to this delivery job.", status_code=403)
        if job.status != "ACCEPTED":
            raise DispatchDomainError(
                "Couriers can only cancel before pickup confirmation; report failure if already picked up.",
                status_code=409,
            )
        courier = job.assigned_courier
        rejected = json.loads(job.rejected_courier_ids_json or "[]")
        if courier.id not in rejected:
            rejected.append(courier.id)
        job.rejected_courier_ids_json = json.dumps(rejected)
        job.assigned_courier_id = None
        job.accepted_at = None
        job.status = "OFFERED"
        job.reassignment_count += 1
        job.cancelled_reason = reason
        tr.status = "APPROVED"
        courier.is_available = True

        _add_delivery_event(
            db,
            job_id=job.id,
            actor_user_id=actor.id,
            event_type="COURIER_CANCELLED_REOFFERED",
            notes=f"Courier {courier.courier_code} cancelled before pickup ({reason}); job re-offered.",
        )
        record_audit_event(
            db,
            actor_user_id=actor.id,
            actor_role=actor.role,
            action="DELIVERY_COURIER_CANCELLED",
            entity_type="delivery_job",
            entity_id=job.id,
            details={"reason": reason, "reassignment_count": job.reassignment_count},
        )
        db.commit()
        return {"job_id": job.id, "status": job.status, "reassignment_count": job.reassignment_count}

    # Admin full cancellation: release reservation and cancel transfer + job
    if job.status == "DELIVERED":
        raise DispatchDomainError("Completed deliveries cannot be cancelled.", status_code=409)

    src_rec = db.execute(
        select(InventoryRecord)
        .where(
            InventoryRecord.facility_id == tr.source_facility_id,
            InventoryRecord.batch_id == tr.batch_id,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if src_rec is not None and src_rec.reserved_quantity >= tr.quantity_requested:
        src_rec.reserved_quantity -= tr.quantity_requested

    if job.assigned_courier is not None:
        job.assigned_courier.is_available = True

    job.status = "CANCELLED"
    job.cancelled_reason = reason
    tr.status = "CANCELLED"

    _add_delivery_event(
        db,
        job_id=job.id,
        actor_user_id=actor.id,
        event_type="CANCELLED",
        notes=reason,
    )
    record_audit_event(
        db,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action="DELIVERY_ADMIN_CANCELLED",
        entity_type="delivery_job",
        entity_id=job.id,
        facility_id=tr.source_facility_id,
        details={"reason": reason},
    )
    db.commit()
    return {"job_id": job.id, "status": job.status, "transfer_status": tr.status}


def mark_delivery_failed(
    db: Session,
    *,
    job_id: int,
    failure_reason: str,
    actor: AuthenticatedUser,
) -> dict:
    """Mark an in-progress delivery as FAILED and release courier availability."""
    job = db.execute(
        select(DeliveryJob)
        .options(joinedload(DeliveryJob.transfer_request), joinedload(DeliveryJob.assigned_courier))
        .where(DeliveryJob.id == job_id)
        .with_for_update(of=DeliveryJob)
    ).scalar_one_or_none()
    if job is None:
        raise DispatchDomainError("Delivery job not found.", status_code=404)

    if actor.role == RoleName.COURIER:
        if job.assigned_courier is None or job.assigned_courier.user_id != actor.id:
            raise DispatchDomainError("You are not assigned to this delivery job.", status_code=403)

    if job.status not in ("ACCEPTED", "PICKED_UP", "IN_TRANSIT"):
        raise DispatchDomainError(f"Cannot mark delivery failed from status '{job.status}'.", status_code=409)

    if job.assigned_courier is not None:
        job.assigned_courier.is_available = True
        rejected = json.loads(job.rejected_courier_ids_json or "[]")
        if job.assigned_courier.id not in rejected:
            rejected.append(job.assigned_courier.id)
            job.rejected_courier_ids_json = json.dumps(rejected)

    job.status = "FAILED"
    job.failure_reason = failure_reason
    job.transfer_request.status = "FAILED"

    _add_delivery_event(
        db,
        job_id=job.id,
        actor_user_id=actor.id,
        event_type="FAILED",
        notes=failure_reason,
    )
    record_audit_event(
        db,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action="DELIVERY_FAILED",
        entity_type="delivery_job",
        entity_id=job.id,
        details={"failure_reason": failure_reason},
    )
    db.commit()
    return {"job_id": job.id, "status": job.status, "failure_reason": failure_reason}


def reassign_delivery_job(
    db: Session,
    *,
    job_id: int,
    notes: Optional[str],
    admin_user: AuthenticatedUser,
) -> dict:
    """Admin reassigns a FAILED or stalled delivery job back into OFFERED pool with fresh OTP."""
    job = db.execute(
        select(DeliveryJob)
        .options(joinedload(DeliveryJob.transfer_request), joinedload(DeliveryJob.assigned_courier))
        .where(DeliveryJob.id == job_id)
        .with_for_update(of=DeliveryJob)
    ).scalar_one_or_none()
    if job is None:
        raise DispatchDomainError("Delivery job not found.", status_code=404)
    if job.status not in ("FAILED", "ACCEPTED", "OFFERED"):
        raise DispatchDomainError(
            f"Cannot reassign delivery job in status '{job.status}'.",
            status_code=409,
        )

    if job.assigned_courier is not None:
        job.assigned_courier.is_available = True
        rejected = json.loads(job.rejected_courier_ids_json or "[]")
        if job.assigned_courier.id not in rejected:
            rejected.append(job.assigned_courier.id)
            job.rejected_courier_ids_json = json.dumps(rejected)

    job.assigned_courier_id = None
    job.status = "OFFERED"
    job.accepted_at = None
    job.picked_up_at = None
    job.failure_reason = None
    job.reassignment_count += 1
    job.transfer_request.status = "APPROVED"
    _issue_fresh_otp(job)

    _add_delivery_event(
        db,
        job_id=job.id,
        actor_user_id=admin_user.id,
        event_type="REASSIGNED",
        notes=notes or f"Job reassigned to courier pool (attempt #{job.reassignment_count}).",
    )
    record_audit_event(
        db,
        actor_user_id=admin_user.id,
        actor_role=admin_user.role,
        action="DELIVERY_REASSIGNED",
        entity_type="delivery_job",
        entity_id=job.id,
        details={"reassignment_count": job.reassignment_count},
    )
    db.commit()
    return {"job_id": job.id, "status": job.status, "reassignment_count": job.reassignment_count}
