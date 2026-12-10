"""Inventory overview, transactions, batch registration, and physical verification endpoints."""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.rbac import AuthenticatedUser, RoleName, assert_facility_scope, require_roles
from app.models.inventory import (
    ConsumptionHistory,
    InventoryRecord,
    InventoryTransaction,
    InventoryValidationIssue,
)
from app.models.medicine import MedicineBatch
from app.schemas.inventory import (
    BatchCreateRequest,
    ConsumptionHistoryPoint,
    InventoryBatchSummary,
    InventoryRecordResponse,
    InventoryTransactionCreateRequest,
    InventoryTransactionResponse,
    InventoryVerifyRequest,
    TransferableAvailabilityResponse,
)
from app.services.inventory_service import (
    InventoryDomainError,
    record_inventory_transaction,
    register_batch,
    verify_inventory_record,
)
from app.services.truth_engine import (
    compute_record_confirmed_transferable,
    get_confirmed_transferable_stock,
)

router = APIRouter(prefix="/api/v1/inventory", tags=["inventory"])


def _to_inventory_response(record: InventoryRecord) -> InventoryRecordResponse:
    return InventoryRecordResponse(
        id=record.id,
        facility_id=record.facility_id,
        facility_code=record.facility.facility_code,
        facility_name=record.facility.name,
        medicine_id=record.medicine_id,
        medicine_code=record.medicine.medicine_code,
        medicine_name=record.medicine.name,
        storage_requirement=record.medicine.storage_requirement,
        batch_id=record.batch_id,
        batch_number=record.batch.batch_number,
        manufacturing_date=record.batch.manufacturing_date,
        expiry_date=record.batch.expiry_date,
        batch_is_valid=record.batch.is_valid,
        quantity_on_hand=record.quantity_on_hand,
        reserved_quantity=record.reserved_quantity,
        quarantined_quantity=record.quarantined_quantity,
        confirmed_transferable_quantity=compute_record_confirmed_transferable(record),
        safety_stock_level=record.safety_stock_level,
        last_verified_at=record.last_verified_at,
        verification_status=record.verification_status,
        is_transferable_confirmed=record.is_transferable_confirmed,
        verification_notes=record.verification_notes,
    )


@router.get("", response_model=list[InventoryRecordResponse])
def list_inventory(
    facility_id: Optional[int] = Query(default=None, gt=0),
    medicine_id: Optional[int] = Query(default=None, gt=0),
    limit: int = Query(default=500, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    target_facility_id = facility_id
    if current_user.role == RoleName.FACILITY_STAFF:
        if facility_id is not None:
            assert_facility_scope(current_user, facility_id)
        target_facility_id = current_user.facility_id

    stmt = (
        select(InventoryRecord)
        .options(
            joinedload(InventoryRecord.facility),
            joinedload(InventoryRecord.medicine),
            joinedload(InventoryRecord.batch),
        )
        .order_by(InventoryRecord.facility_id, InventoryRecord.medicine_id, InventoryRecord.id)
    )
    if target_facility_id is not None:
        stmt = stmt.where(InventoryRecord.facility_id == target_facility_id)
    if medicine_id is not None:
        stmt = stmt.where(InventoryRecord.medicine_id == medicine_id)
    stmt = stmt.offset(offset).limit(limit)

    records = db.execute(stmt).scalars().all()
    return [_to_inventory_response(rec) for rec in records]


@router.get("/batches", response_model=list[InventoryBatchSummary])
def list_batches(
    medicine_id: Optional[int] = Query(default=None, gt=0),
    limit: int = Query(default=500, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    stmt = select(MedicineBatch).order_by(MedicineBatch.expiry_date.asc(), MedicineBatch.id.asc())
    if current_user.role == RoleName.FACILITY_STAFF and current_user.facility_id is not None:
        fid = current_user.facility_id
        rec_batches = select(InventoryRecord.batch_id).where(InventoryRecord.facility_id == fid)
        tx_batches = select(InventoryTransaction.batch_id).where(InventoryTransaction.facility_id == fid)
        issue_batches = select(InventoryValidationIssue.batch_id).where(
            InventoryValidationIssue.facility_id == fid,
            InventoryValidationIssue.batch_id.is_not(None),
        )
        stmt = stmt.where(
            or_(
                MedicineBatch.id.in_(rec_batches),
                MedicineBatch.id.in_(tx_batches),
                MedicineBatch.id.in_(issue_batches),
            )
        )
    if medicine_id is not None:
        stmt = stmt.where(MedicineBatch.medicine_id == medicine_id)
    stmt = stmt.offset(offset).limit(limit)
    return db.execute(stmt).scalars().all()


@router.get("/transactions", response_model=list[InventoryTransactionResponse])
def list_inventory_transactions(
    facility_id: Optional[int] = Query(default=None, gt=0),
    medicine_id: Optional[int] = Query(default=None, gt=0),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    target_facility_id = facility_id
    if current_user.role == RoleName.FACILITY_STAFF:
        if facility_id is not None:
            assert_facility_scope(current_user, facility_id)
        target_facility_id = current_user.facility_id

    stmt = (
        select(InventoryTransaction)
        .order_by(InventoryTransaction.created_at.desc(), InventoryTransaction.id.desc())
        .offset(offset)
        .limit(limit)
    )
    if target_facility_id is not None:
        stmt = stmt.where(InventoryTransaction.facility_id == target_facility_id)
    if medicine_id is not None:
        stmt = stmt.where(InventoryTransaction.medicine_id == medicine_id)
    rows = db.execute(stmt).scalars().all()
    return [
        InventoryTransactionResponse(
            id=tx.id,
            transaction_ref=tx.transaction_ref,
            inventory_record_id=tx.inventory_record_id,
            facility_id=tx.facility_id,
            medicine_id=tx.medicine_id,
            batch_id=tx.batch_id,
            transaction_type=tx.transaction_type,
            quantity_delta=tx.quantity_delta,
            previous_quantity=tx.previous_quantity,
            new_quantity=tx.new_quantity,
            has_supporting_document=tx.has_supporting_document,
            reference_note=tx.reference_note,
            created_at=tx.created_at,
            truth_engine_warnings=[],
        )
        for tx in rows
    ]


@router.get("/consumption-history", response_model=list[ConsumptionHistoryPoint])
def list_consumption_history(
    facility_id: Optional[int] = Query(default=None, gt=0),
    medicine_id: Optional[int] = Query(default=None, gt=0),
    limit: int = Query(default=1000, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    target_facility_id = facility_id
    if current_user.role == RoleName.FACILITY_STAFF:
        if facility_id is not None:
            assert_facility_scope(current_user, facility_id)
        target_facility_id = current_user.facility_id

    stmt = select(ConsumptionHistory).order_by(ConsumptionHistory.usage_date.asc(), ConsumptionHistory.id.asc())
    if target_facility_id is not None:
        stmt = stmt.where(ConsumptionHistory.facility_id == target_facility_id)
    if medicine_id is not None:
        stmt = stmt.where(ConsumptionHistory.medicine_id == medicine_id)
    return db.execute(stmt.offset(offset).limit(limit)).scalars().all()


@router.post("/batches", response_model=InventoryBatchSummary, status_code=status.HTTP_201_CREATED)
def create_batch(
    payload: BatchCreateRequest,
    facility_id: Optional[int] = Query(default=None, gt=0),
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    issue_facility_id = current_user.facility_id if current_user.role == RoleName.FACILITY_STAFF else facility_id
    if facility_id is not None:
        assert_facility_scope(current_user, facility_id)

    try:
        batch = register_batch(
            db,
            medicine_id=payload.medicine_id,
            supplier_id=payload.supplier_id,
            batch_number=payload.batch_number.strip(),
            manufacturing_date=payload.manufacturing_date,
            expiry_date=payload.expiry_date,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
            facility_id_for_issue=issue_facility_id,
        )
    except InventoryDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return batch


@router.post("/transactions", response_model=InventoryTransactionResponse, status_code=status.HTTP_201_CREATED)
def create_inventory_transaction(
    payload: InventoryTransactionCreateRequest,
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    assert_facility_scope(current_user, payload.facility_id)
    try:
        tx, warnings = record_inventory_transaction(
            db,
            transaction_ref=payload.transaction_ref.strip(),
            facility_id=payload.facility_id,
            medicine_id=payload.medicine_id,
            batch_id=payload.batch_id,
            transaction_type=payload.transaction_type,
            quantity_delta=payload.quantity_delta,
            has_supporting_document=payload.has_supporting_document,
            reference_note=payload.reference_note,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
        )
    except InventoryDomainError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"message": exc.message, "issue_type": exc.issue_type},
        ) from exc

    return InventoryTransactionResponse(
        id=tx.id,
        transaction_ref=tx.transaction_ref,
        inventory_record_id=tx.inventory_record_id,
        facility_id=tx.facility_id,
        medicine_id=tx.medicine_id,
        batch_id=tx.batch_id,
        transaction_type=tx.transaction_type,
        quantity_delta=tx.quantity_delta,
        previous_quantity=tx.previous_quantity,
        new_quantity=tx.new_quantity,
        has_supporting_document=tx.has_supporting_document,
        reference_note=tx.reference_note,
        created_at=tx.created_at,
        truth_engine_warnings=warnings,
    )


@router.post("/{record_id}/verify", response_model=InventoryRecordResponse)
def verify_record(
    record_id: int,
    payload: InventoryVerifyRequest,
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    record = db.execute(
        select(InventoryRecord)
        .options(
            joinedload(InventoryRecord.facility),
            joinedload(InventoryRecord.medicine),
            joinedload(InventoryRecord.batch),
        )
        .where(InventoryRecord.id == record_id)
    ).scalar_one_or_none()
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inventory record not found.")

    assert_facility_scope(current_user, record.facility_id)
    try:
        updated = verify_inventory_record(
            db,
            record=record,
            physical_counted_quantity=payload.physical_counted_quantity,
            notes=payload.notes,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
        )
    except InventoryDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _to_inventory_response(updated)


@router.get("/transferable-availability", response_model=TransferableAvailabilityResponse)
def get_transferable_availability(
    facility_id: int = Query(..., gt=0),
    medicine_id: int = Query(..., gt=0),
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    assert_facility_scope(current_user, facility_id)
    summary = get_confirmed_transferable_stock(db, facility_id=facility_id, medicine_id=medicine_id)
    return TransferableAvailabilityResponse(
        facility_id=facility_id,
        medicine_id=medicine_id,
        **summary,
    )
