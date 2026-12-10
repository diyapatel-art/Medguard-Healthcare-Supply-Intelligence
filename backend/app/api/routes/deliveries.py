"""Courier Portal and Admin Dispatch Monitoring endpoints."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.database import get_db
from app.core.rbac import AuthenticatedUser, RoleName, require_roles
from app.models.operations import CourierProfile, DeliveryJob, TransferRequest
from app.schemas.dispatch import (
    CourierJobResponse,
    CourierNoteRequest,
    CourierReasonRequest,
    OtpConfirmRequest,
)
from app.services.dispatch_service import (
    DispatchDomainError,
    accept_delivery_offer,
    cancel_or_release_delivery,
    confirm_delivery_with_otp,
    list_courier_assigned_jobs,
    list_courier_offers,
    mark_delivery_failed,
    reassign_delivery_job,
    reject_delivery_offer,
    transition_courier_status,
)

router = APIRouter(prefix="/api/v1/deliveries", tags=["deliveries"])


@router.get("/offers", response_model=list[CourierJobResponse])
def get_courier_offers(
    courier_user: AuthenticatedUser = Depends(require_roles(RoleName.COURIER)),
    db: Session = Depends(get_db),
):
    try:
        return list_courier_offers(db, courier_user=courier_user)
    except DispatchDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/my-jobs", response_model=list[CourierJobResponse])
def get_my_courier_jobs(
    courier_user: AuthenticatedUser = Depends(require_roles(RoleName.COURIER)),
    db: Session = Depends(get_db),
):
    try:
        return list_courier_assigned_jobs(db, courier_user=courier_user)
    except DispatchDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/monitoring")
def get_admin_dispatch_monitoring(
    _admin_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN)),
    db: Session = Depends(get_db),
):
    couriers = db.execute(select(CourierProfile).options(joinedload(CourierProfile.user))).scalars().all()
    jobs = db.execute(
        select(DeliveryJob)
        .options(
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.source_facility),
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.destination_facility),
            joinedload(DeliveryJob.transfer_request).joinedload(TransferRequest.medicine),
            joinedload(DeliveryJob.assigned_courier).joinedload(CourierProfile.user),
            selectinload(DeliveryJob.events),
        )
        .order_by(DeliveryJob.created_at.desc())
    ).scalars().all()

    return {
        "couriers": [
            {
                "id": c.id,
                "courier_code": c.courier_code,
                "full_name": c.user.full_name,
                "vehicle_type": c.vehicle_type,
                "max_capacity_units": c.max_capacity_units,
                "cold_chain_certified": c.cold_chain_certified,
                "controlled_substance_certified": c.controlled_substance_certified,
                "is_available": c.is_available,
                "simulated_zone": c.simulated_zone,
                "simulated_latitude": c.simulated_latitude,
                "simulated_longitude": c.simulated_longitude,
            }
            for c in couriers
        ],
        "jobs": [
            {
                "id": j.id,
                "job_code": j.job_code,
                "transfer_request_id": j.transfer_request_id,
                "status": j.status,
                "medicine_name": j.transfer_request.medicine.name,
                "package_units": j.package_units,
                "requires_cold_chain": j.requires_cold_chain,
                "source_facility_name": j.transfer_request.source_facility.name,
                "destination_facility_name": j.transfer_request.destination_facility.name,
                "assigned_courier_code": j.assigned_courier.courier_code if j.assigned_courier else None,
                "assigned_courier_name": j.assigned_courier.user.full_name if j.assigned_courier else None,
                "estimated_distance_km": j.estimated_distance_km,
                "estimated_travel_minutes": j.estimated_travel_minutes,
                "reassignment_count": j.reassignment_count,
                "failure_reason": j.failure_reason,
                "events": [
                    {"id": e.id, "event_type": e.event_type, "notes": e.notes, "created_at": e.created_at}
                    for e in sorted(j.events, key=lambda ev: (ev.created_at, ev.id))
                ],
            }
            for j in jobs
        ],
    }


@router.post("/{job_id}/accept", response_model=CourierJobResponse)
def accept_offer(
    job_id: int,
    courier_user: AuthenticatedUser = Depends(require_roles(RoleName.COURIER)),
    db: Session = Depends(get_db),
):
    try:
        return accept_delivery_offer(db, job_id=job_id, courier_user=courier_user)
    except DispatchDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/{job_id}/reject")
def reject_offer(
    job_id: int,
    payload: CourierNoteRequest = CourierNoteRequest(),
    courier_user: AuthenticatedUser = Depends(require_roles(RoleName.COURIER)),
    db: Session = Depends(get_db),
):
    try:
        return reject_delivery_offer(db, job_id=job_id, reason=payload.notes, courier_user=courier_user)
    except DispatchDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/{job_id}/pickup", response_model=CourierJobResponse)
def confirm_pickup(
    job_id: int,
    payload: CourierNoteRequest = CourierNoteRequest(),
    courier_user: AuthenticatedUser = Depends(require_roles(RoleName.COURIER)),
    db: Session = Depends(get_db),
):
    try:
        return transition_courier_status(
            db, job_id=job_id, target_status="PICKED_UP", notes=payload.notes, courier_user=courier_user
        )
    except DispatchDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/{job_id}/in-transit", response_model=CourierJobResponse)
def mark_in_transit(
    job_id: int,
    payload: CourierNoteRequest = CourierNoteRequest(),
    courier_user: AuthenticatedUser = Depends(require_roles(RoleName.COURIER)),
    db: Session = Depends(get_db),
):
    try:
        return transition_courier_status(
            db, job_id=job_id, target_status="IN_TRANSIT", notes=payload.notes, courier_user=courier_user
        )
    except DispatchDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/{job_id}/confirm-delivery")
def confirm_delivery_by_courier(
    job_id: int,
    payload: OtpConfirmRequest,
    courier_user: AuthenticatedUser = Depends(require_roles(RoleName.COURIER)),
    db: Session = Depends(get_db),
):
    try:
        return confirm_delivery_with_otp(db, job_id=job_id, otp_code=payload.otp_code, actor=courier_user)
    except DispatchDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/{job_id}/cancel")
def cancel_delivery(
    job_id: int,
    payload: CourierReasonRequest,
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.COURIER, RoleName.ADMIN)),
    db: Session = Depends(get_db),
):
    try:
        return cancel_or_release_delivery(db, job_id=job_id, reason=payload.reason, actor=current_user)
    except DispatchDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/{job_id}/fail")
def fail_delivery(
    job_id: int,
    payload: CourierReasonRequest,
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.COURIER, RoleName.ADMIN)),
    db: Session = Depends(get_db),
):
    try:
        return mark_delivery_failed(db, job_id=job_id, failure_reason=payload.reason, actor=current_user)
    except DispatchDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/{job_id}/reassign")
def reassign_delivery(
    job_id: int,
    payload: CourierNoteRequest = CourierNoteRequest(),
    admin_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN)),
    db: Session = Depends(get_db),
):
    try:
        return reassign_delivery_job(db, job_id=job_id, notes=payload.notes, admin_user=admin_user)
    except DispatchDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
