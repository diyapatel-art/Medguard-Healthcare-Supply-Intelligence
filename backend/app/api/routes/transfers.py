"""Medicine transfer requests, admin approvals, and facility OTP handover endpoints."""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.rbac import AuthenticatedUser, RoleName, require_roles
from app.models.operations import TransferRequest
from app.schemas.dispatch import (
    HandoverOtpResponse,
    OtpConfirmRequest,
    TransferCreateRequest,
    TransferResponse,
    TransferReviewRequest,
)
from app.services.dispatch_service import (
    DispatchDomainError,
    confirm_delivery_with_otp,
    create_transfer_request,
    get_handover_otp_for_receiver,
    review_transfer_request,
)

router = APIRouter(prefix="/api/v1/transfers", tags=["transfers"])


def _to_transfer_response(tr: TransferRequest) -> TransferResponse:
    return TransferResponse(
        id=tr.id,
        request_code=tr.request_code,
        source_facility_id=tr.source_facility_id,
        source_facility_name=tr.source_facility.name,
        destination_facility_id=tr.destination_facility_id,
        destination_facility_name=tr.destination_facility.name,
        medicine_id=tr.medicine_id,
        medicine_name=tr.medicine.name,
        batch_id=tr.batch_id,
        quantity_requested=tr.quantity_requested,
        urgency=tr.urgency,
        status=tr.status,
        feasibility_score=tr.feasibility_score,
        estimated_distance_km=tr.estimated_distance_km,
        estimated_travel_minutes=tr.estimated_travel_minutes,
        rationale=tr.rationale,
        rejection_reason=tr.rejection_reason,
        delivery_job_id=tr.delivery_job.id if tr.delivery_job else None,
        delivery_job_status=tr.delivery_job.status if tr.delivery_job else None,
        created_at=tr.created_at,
    )


@router.get("", response_model=list[TransferResponse])
def list_transfers(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    stmt = (
        select(TransferRequest)
        .options(
            joinedload(TransferRequest.source_facility),
            joinedload(TransferRequest.destination_facility),
            joinedload(TransferRequest.medicine),
            joinedload(TransferRequest.delivery_job),
        )
        .order_by(TransferRequest.created_at.desc(), TransferRequest.id.desc())
    )
    if current_user.role == RoleName.FACILITY_STAFF:
        stmt = stmt.where(
            or_(
                TransferRequest.source_facility_id == current_user.facility_id,
                TransferRequest.destination_facility_id == current_user.facility_id,
            )
        )
    if status_filter:
        stmt = stmt.where(TransferRequest.status == status_filter)

    rows = db.execute(stmt.offset(offset).limit(limit)).scalars().all()
    return [_to_transfer_response(r) for r in rows]


@router.post("", response_model=TransferResponse, status_code=status.HTTP_201_CREATED)
def create_transfer(
    payload: TransferCreateRequest,
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    try:
        tr = create_transfer_request(
            db,
            source_facility_id=payload.source_facility_id,
            destination_facility_id=payload.destination_facility_id,
            medicine_id=payload.medicine_id,
            quantity_requested=payload.quantity_requested,
            urgency=payload.urgency,
            actor=current_user,
        )
    except DispatchDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    loaded = db.execute(
        select(TransferRequest)
        .options(
            joinedload(TransferRequest.source_facility),
            joinedload(TransferRequest.destination_facility),
            joinedload(TransferRequest.medicine),
            joinedload(TransferRequest.delivery_job),
        )
        .where(TransferRequest.id == tr.id)
    ).scalar_one()
    return _to_transfer_response(loaded)


@router.post("/{transfer_id}/review", response_model=TransferResponse)
def review_transfer(
    transfer_id: int,
    payload: TransferReviewRequest,
    admin_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN)),
    db: Session = Depends(get_db),
):
    try:
        tr = review_transfer_request(
            db,
            transfer_id=transfer_id,
            decision=payload.decision,
            decision_notes=payload.decision_notes,
            admin_user=admin_user,
        )
    except DispatchDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    loaded = db.execute(
        select(TransferRequest)
        .options(
            joinedload(TransferRequest.source_facility),
            joinedload(TransferRequest.destination_facility),
            joinedload(TransferRequest.medicine),
            joinedload(TransferRequest.delivery_job),
        )
        .where(TransferRequest.id == tr.id)
    ).scalar_one()
    return _to_transfer_response(loaded)


@router.get("/{transfer_id}/handover-otp", response_model=HandoverOtpResponse)
def retrieve_handover_otp(
    transfer_id: int,
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    try:
        return get_handover_otp_for_receiver(db, transfer_id=transfer_id, actor=current_user)
    except DispatchDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/{transfer_id}/confirm-handover")
def confirm_transfer_handover(
    transfer_id: int,
    payload: OtpConfirmRequest,
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    tr = db.execute(
        select(TransferRequest).options(joinedload(TransferRequest.delivery_job)).where(TransferRequest.id == transfer_id)
    ).scalar_one_or_none()
    if tr is None or tr.delivery_job is None:
        raise HTTPException(status_code=404, detail="Delivery job not found for transfer.")
    try:
        return confirm_delivery_with_otp(
            db,
            job_id=tr.delivery_job.id,
            otp_code=payload.otp_code,
            actor=current_user,
        )
    except DispatchDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
