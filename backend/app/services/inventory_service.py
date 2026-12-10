"""Atomic inventory transaction, batch registration, and physical verification services."""

from datetime import date, datetime, timezone
from typing import Optional
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models.facility import HealthcareFacility
from app.models.inventory import (
    InventoryRecord,
    InventoryTransaction,
    InventoryValidationIssue,
)
from app.models.medicine import Medicine, MedicineBatch
from app.services.audit_service import record_audit_event
from app.services.truth_engine import (
    IssueType,
    VerificationStatus,
    _create_issue_if_not_open,
    detect_unusual_stock_jump,
    validate_batch_dates,
)


class InventoryDomainError(Exception):
    """Structured domain exception mapped to HTTP status codes."""

    def __init__(self, message: str, *, status_code: int = 400, issue_type: Optional[str] = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.issue_type = issue_type


def register_batch(
    db: Session,
    *,
    medicine_id: int,
    supplier_id: Optional[int],
    batch_number: str,
    manufacturing_date,
    expiry_date,
    actor_user_id: Optional[int],
    actor_role: str,
    facility_id_for_issue: Optional[int] = None,
) -> MedicineBatch:
    """Register a medicine batch while running Expiry Contradiction checks."""
    medicine = db.execute(select(Medicine).where(Medicine.id == medicine_id)).scalar_one_or_none()
    if medicine is None:
        raise InventoryDomainError("Medicine not found.", status_code=404)

    existing = db.execute(
        select(MedicineBatch).where(
            MedicineBatch.medicine_id == medicine_id,
            MedicineBatch.batch_number == batch_number,
        )
    ).scalar_one_or_none()
    if existing is not None:
        if (
            existing.is_valid
            and existing.manufacturing_date == manufacturing_date
            and existing.expiry_date == expiry_date
        ):
            return existing
        raise InventoryDomainError(
            f"Batch '{batch_number}' already exists for medicine ID {medicine_id} with conflicting attributes or invalid status.",
            status_code=409,
        )

    batch = MedicineBatch(
        medicine_id=medicine_id,
        supplier_id=supplier_id,
        batch_number=batch_number,
        manufacturing_date=manufacturing_date,
        expiry_date=expiry_date,
        is_valid=True,
    )
    db.add(batch)
    db.flush()

    validate_batch_dates(db, batch, facility_id=facility_id_for_issue)

    record_audit_event(
        db,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="BATCH_REGISTERED",
        entity_type="medicine_batch",
        entity_id=batch.id,
        facility_id=facility_id_for_issue,
        outcome="FLAGGED" if not batch.is_valid else "SUCCESS",
        details={
            "batch_number": batch.batch_number,
            "is_valid": batch.is_valid,
            "validation_notes": batch.validation_notes,
        },
    )
    db.commit()
    db.refresh(batch)
    return batch


def record_inventory_transaction(
    db: Session,
    *,
    transaction_ref: str,
    facility_id: int,
    medicine_id: int,
    batch_id: int,
    transaction_type: str,
    quantity_delta: int,
    has_supporting_document: bool,
    reference_note: Optional[str],
    actor_user_id: Optional[int],
    actor_role: str,
) -> tuple[InventoryTransaction, list[str]]:
    """Atomically apply an inventory transaction with Truth Engine validation."""
    # Check #2: Duplicate transaction reference protection
    existing_tx = db.execute(
        select(InventoryTransaction).where(InventoryTransaction.transaction_ref == transaction_ref)
    ).scalar_one_or_none()
    if existing_tx is not None:
        _create_issue_if_not_open(
            db,
            facility_id=facility_id,
            medicine_id=medicine_id,
            batch_id=batch_id,
            inventory_record_id=existing_tx.inventory_record_id,
            transaction_ref=transaction_ref,
            issue_type=IssueType.DUPLICATE_TRANSACTION,
            severity="HIGH",
            explanation=(
                f"Duplicate transaction reference '{transaction_ref}' submitted. "
                f"Original transaction #{existing_tx.id} already updated inventory."
            ),
            recommended_action="Ignore duplicate submission and reconcile source receipt logs.",
            blocks_transfer=False,
        )
        record_audit_event(
            db,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            action="INVENTORY_DUPLICATE_TRANSACTION_BLOCKED",
            entity_type="inventory_transaction",
            entity_id=transaction_ref,
            facility_id=facility_id,
            outcome="BLOCKED",
            details={"existing_transaction_id": existing_tx.id},
        )
        db.commit()
        raise InventoryDomainError(
            f"Duplicate transaction reference '{transaction_ref}' rejected to prevent double counting.",
            status_code=409,
            issue_type=IssueType.DUPLICATE_TRANSACTION,
        )

    # Enforce sign discipline per transaction type
    if transaction_type == "RECEIPT" and quantity_delta <= 0:
        if quantity_delta == 0:
            raise InventoryDomainError("Receipt quantity_delta must be positive.", status_code=422)
    elif transaction_type == "CONSUMPTION" and quantity_delta >= 0:
        raise InventoryDomainError(
            "Consumption transactions must specify a negative quantity_delta.",
            status_code=422,
        )
    elif transaction_type == "ADJUSTMENT" and quantity_delta == 0:
        raise InventoryDomainError("Adjustment quantity_delta cannot be zero.", status_code=422)

    facility = db.execute(
        select(HealthcareFacility).where(HealthcareFacility.id == facility_id)
    ).scalar_one_or_none()
    if facility is None:
        raise InventoryDomainError("Healthcare facility not found.", status_code=404)

    batch = db.execute(select(MedicineBatch).where(MedicineBatch.id == batch_id)).scalar_one_or_none()
    if batch is None or batch.medicine_id != medicine_id:
        raise InventoryDomainError("Batch not found for specified medicine.", status_code=404)

    # Lock record row for atomic update on PostgreSQL (no-op on SQLite, transaction-safe)
    record = db.execute(
        select(InventoryRecord)
        .where(
            InventoryRecord.facility_id == facility_id,
            InventoryRecord.batch_id == batch_id,
        )
        .with_for_update()
    ).scalar_one_or_none()

    previous_quantity = record.quantity_on_hand if record is not None else 0
    new_quantity = previous_quantity + quantity_delta
    warnings: list[str] = []

    if record is not None and new_quantity >= 0 and new_quantity < record.reserved_quantity:
        raise InventoryDomainError(
            f"Cannot reduce stock to {new_quantity}: {record.reserved_quantity} units are reserved for approved transfers.",
            status_code=409,
        )

    # Check #1: Impossible Stock (negative resulting stock or negative receipt)
    if new_quantity < 0 or (transaction_type == "RECEIPT" and quantity_delta < 0):
        _create_issue_if_not_open(
            db,
            facility_id=facility_id,
            medicine_id=medicine_id,
            batch_id=batch_id,
            inventory_record_id=record.id if record is not None else None,
            transaction_ref=transaction_ref,
            issue_type=IssueType.IMPOSSIBLE_STOCK,
            severity="CRITICAL",
            explanation=(
                f"Rejected transaction '{transaction_ref}' ({transaction_type} {quantity_delta}): "
                f"would yield impossible negative inventory ({new_quantity} units from {previous_quantity})."
            ),
            recommended_action=(
                "Perform physical stock verification and correct prior missed receipts or consumption entries."
            ),
            blocks_transfer=True,
        )
        record_audit_event(
            db,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            action="INVENTORY_IMPOSSIBLE_STOCK_BLOCKED",
            entity_type="inventory_record",
            entity_id=record.id if record is not None else f"{facility_id}:{batch_id}",
            facility_id=facility_id,
            outcome="BLOCKED",
            details={
                "transaction_ref": transaction_ref,
                "previous_quantity": previous_quantity,
                "quantity_delta": quantity_delta,
                "attempted_new_quantity": new_quantity,
            },
        )
        db.commit()
        raise InventoryDomainError(
            f"Impossible stock detected: resulting quantity ({new_quantity}) cannot be negative.",
            status_code=422,
            issue_type=IssueType.IMPOSSIBLE_STOCK,
        )

    if record is None:
        record = InventoryRecord(
            facility_id=facility_id,
            medicine_id=medicine_id,
            batch_id=batch_id,
            quantity_on_hand=0,
            reserved_quantity=0,
            safety_stock_level=50,
            last_verified_at=datetime.now(timezone.utc),
            verification_status=VerificationStatus.VERIFIED,
            is_transferable_confirmed=True,
        )
        db.add(record)
        db.flush()

    # Check #3: Batch Expiry Contradiction
    expiry_issue = validate_batch_dates(
        db,
        batch,
        facility_id=facility_id,
        inventory_record_id=record.id,
    )
    if expiry_issue is not None:
        record.verification_status = VerificationStatus.INVALID
        record.is_transferable_confirmed = False
        warnings.append(
            "Batch has an expiry contradiction (expiry <= manufacturing) and is excluded from transferable stock."
        )

    # Check #4: Unusual Stock Jump
    is_jump, jump_reason = detect_unusual_stock_jump(
        previous_quantity=previous_quantity,
        quantity_delta=quantity_delta,
        transaction_type=transaction_type,
        has_supporting_document=has_supporting_document,
    )
    if is_jump:
        record.verification_status = VerificationStatus.QUARANTINED
        record.is_transferable_confirmed = False
        record.quarantined_quantity += quantity_delta
        record.verification_notes = jump_reason
        _create_issue_if_not_open(
            db,
            facility_id=facility_id,
            medicine_id=medicine_id,
            batch_id=batch_id,
            inventory_record_id=record.id,
            transaction_ref=transaction_ref,
            issue_type=IssueType.UNUSUAL_STOCK_JUMP,
            severity="HIGH",
            explanation=jump_reason,
            recommended_action=(
                "Quarantined jump quantity until a facility supervisor or administrator uploads a "
                "receipt reference and verifies physical stock."
            ),
            blocks_transfer=True,
        )
        warnings.append(f"Unusual stock jump detected and quarantined: {jump_reason}")

    # Apply atomic quantity update and append transaction ledger
    record.quantity_on_hand = new_quantity
    tx = InventoryTransaction(
        transaction_ref=transaction_ref,
        inventory_record_id=record.id,
        facility_id=facility_id,
        medicine_id=medicine_id,
        batch_id=batch_id,
        transaction_type=transaction_type,
        quantity_delta=quantity_delta,
        previous_quantity=previous_quantity,
        new_quantity=new_quantity,
        has_supporting_document=has_supporting_document,
        reference_note=reference_note,
        created_by_user_id=actor_user_id,
    )
    db.add(tx)

    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise InventoryDomainError(
            f"Duplicate or conflicting transaction reference '{transaction_ref}'.",
            status_code=409,
            issue_type=IssueType.DUPLICATE_TRANSACTION,
        ) from exc

    record_audit_event(
        db,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="INVENTORY_TRANSACTION_RECORDED",
        entity_type="inventory_transaction",
        entity_id=tx.id,
        facility_id=facility_id,
        outcome="FLAGGED" if warnings else "SUCCESS",
        details={
            "transaction_ref": transaction_ref,
            "transaction_type": transaction_type,
            "quantity_delta": quantity_delta,
            "previous_quantity": previous_quantity,
            "new_quantity": new_quantity,
            "warnings": warnings,
        },
    )
    db.commit()
    db.refresh(tx)
    return tx, warnings


def verify_inventory_record(
    db: Session,
    *,
    record: InventoryRecord,
    physical_counted_quantity: int,
    notes: Optional[str],
    actor_user_id: int,
    actor_role: str,
) -> InventoryRecord:
    """Physically verify an inventory record, resolving stale status if batch is valid and unexpired."""
    if physical_counted_quantity < 0:
        raise InventoryDomainError("Physical count cannot be negative.", status_code=422)
    if physical_counted_quantity < record.reserved_quantity:
        raise InventoryDomainError(
            f"Physical count ({physical_counted_quantity}) is below active transfer reservation ({record.reserved_quantity}).",
            status_code=409,
        )

    now = datetime.now(timezone.utc)
    today = now.date()
    previous_quantity = record.quantity_on_hand
    record.quantity_on_hand = physical_counted_quantity
    record.last_verified_at = now
    record.verification_notes = notes or "Physical verification completed."

    if record.batch is not None and not record.batch.is_valid:
        record.quarantined_quantity = 0
        record.verification_status = VerificationStatus.INVALID
        record.is_transferable_confirmed = False
    elif record.batch is not None and record.batch.expiry_date <= today:
        record.quarantined_quantity = 0
        record.verification_status = VerificationStatus.VERIFIED
        record.is_transferable_confirmed = False
        record.verification_notes = f"{record.verification_notes} (Batch expired on {record.batch.expiry_date})"
    else:
        resolvable_types = (
            [IssueType.STALE_INVENTORY, IssueType.UNUSUAL_STOCK_JUMP]
            if actor_role == "ADMIN"
            else [IssueType.STALE_INVENTORY]
        )
        open_issues = db.execute(
            select(InventoryValidationIssue).where(
                InventoryValidationIssue.inventory_record_id == record.id,
                InventoryValidationIssue.status == "OPEN",
                InventoryValidationIssue.issue_type.in_(resolvable_types),
            )
        ).scalars().all()
        for iss in open_issues:
            iss.status = "RESOLVED"
            iss.resolved_by_user_id = actor_user_id
            iss.resolved_at = now
            iss.resolution_note = notes or "Resolved via physical inventory verification."
        db.flush()

        remaining_blocking = db.execute(
            select(InventoryValidationIssue).where(
                InventoryValidationIssue.inventory_record_id == record.id,
                InventoryValidationIssue.status == "OPEN",
                InventoryValidationIssue.blocks_transfer.is_(True),
            )
        ).scalars().first()
        if remaining_blocking is not None:
            record.quarantined_quantity = physical_counted_quantity
            record.verification_status = VerificationStatus.QUARANTINED
            record.is_transferable_confirmed = False
        else:
            record.quarantined_quantity = 0
            record.verification_status = VerificationStatus.VERIFIED
            record.is_transferable_confirmed = True

    if previous_quantity != physical_counted_quantity:
        tx_ref = f"VERIFY-{record.id}-{int(now.timestamp() * 1000)}"
        db.add(
            InventoryTransaction(
                transaction_ref=tx_ref,
                inventory_record_id=record.id,
                facility_id=record.facility_id,
                medicine_id=record.medicine_id,
                batch_id=record.batch_id,
                transaction_type="ADJUSTMENT",
                quantity_delta=physical_counted_quantity - previous_quantity,
                previous_quantity=previous_quantity,
                new_quantity=physical_counted_quantity,
                has_supporting_document=True,
                reference_note=notes or "Physical verification count adjustment",
                created_by_user_id=actor_user_id,
            )
        )

    record_audit_event(
        db,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="INVENTORY_VERIFIED",
        entity_type="inventory_record",
        entity_id=record.id,
        facility_id=record.facility_id,
        details={
            "previous_quantity": previous_quantity,
            "physical_counted_quantity": physical_counted_quantity,
            "verification_status": record.verification_status,
        },
    )
    db.commit()
    db.refresh(record)
    return record
