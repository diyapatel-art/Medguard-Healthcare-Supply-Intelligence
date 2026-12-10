"""Module 1: Inventory Truth Engine.

Validates inventory integrity before records can be trusted for predictions or redistribution:
1. IMPOSSIBLE_STOCK (negative inventory)
2. DUPLICATE_TRANSACTION (duplicate transaction references)
3. EXPIRY_CONTRADICTION (expiry_date <= manufacturing_date)
4. UNUSUAL_STOCK_JUMP (large unexplained upward stock jump without valid receipt documentation)
5. STALE_INVENTORY (last physical verification >= stale_inventory_days, default 30 days)

Critical rule: Invalid, stale, quarantined, or expired stock is NEVER counted as confirmed transferable inventory.
"""

from datetime import date, datetime, timezone
from typing import Optional
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.models.inventory import (
    InventoryRecord,
    InventoryTransaction,
    InventoryValidationIssue,
)
from app.models.medicine import MedicineBatch
from app.services.audit_service import record_audit_event


class IssueType:
    IMPOSSIBLE_STOCK = "IMPOSSIBLE_STOCK"
    DUPLICATE_TRANSACTION = "DUPLICATE_TRANSACTION"
    EXPIRY_CONTRADICTION = "EXPIRY_CONTRADICTION"
    UNUSUAL_STOCK_JUMP = "UNUSUAL_STOCK_JUMP"
    STALE_INVENTORY = "STALE_INVENTORY"


class VerificationStatus:
    VERIFIED = "VERIFIED"
    STALE = "STALE"
    QUARANTINED = "QUARANTINED"
    INVALID = "INVALID"


def _ensure_aware_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _create_issue_if_not_open(
    db: Session,
    *,
    facility_id: int,
    medicine_id: int,
    batch_id: Optional[int],
    inventory_record_id: Optional[int],
    transaction_ref: Optional[str],
    issue_type: str,
    severity: str,
    explanation: str,
    recommended_action: str,
    blocks_transfer: bool = True,
) -> tuple[InventoryValidationIssue, bool]:
    """Create an OPEN validation issue unless an identical OPEN issue already exists."""
    stmt = select(InventoryValidationIssue).where(
        InventoryValidationIssue.facility_id == facility_id,
        InventoryValidationIssue.medicine_id == medicine_id,
        InventoryValidationIssue.issue_type == issue_type,
        InventoryValidationIssue.status == "OPEN",
    )
    if batch_id is not None:
        stmt = stmt.where(InventoryValidationIssue.batch_id == batch_id)
    if inventory_record_id is not None:
        stmt = stmt.where(InventoryValidationIssue.inventory_record_id == inventory_record_id)
    if transaction_ref is not None:
        stmt = stmt.where(InventoryValidationIssue.transaction_ref == transaction_ref)

    existing = db.execute(stmt).scalar_one_or_none()
    if existing is not None:
        return existing, False

    issue = InventoryValidationIssue(
        facility_id=facility_id,
        medicine_id=medicine_id,
        batch_id=batch_id,
        inventory_record_id=inventory_record_id,
        transaction_ref=transaction_ref,
        issue_type=issue_type,
        severity=severity,
        explanation=explanation,
        recommended_action=recommended_action,
        status="OPEN",
        blocks_transfer=blocks_transfer,
    )
    db.add(issue)
    db.flush()
    return issue, True


def validate_batch_dates(
    db: Session,
    batch: MedicineBatch,
    *,
    facility_id: Optional[int] = None,
    inventory_record_id: Optional[int] = None,
) -> Optional[InventoryValidationIssue]:
    """Check #3: Detect expiry date occurring on or before manufacturing date."""
    if batch.expiry_date <= batch.manufacturing_date:
        batch.is_valid = False
        batch.validation_notes = (
            f"Expiry contradiction: expiry_date ({batch.expiry_date}) is on or before "
            f"manufacturing_date ({batch.manufacturing_date})."
        )
        if facility_id is not None:
            issue, _ = _create_issue_if_not_open(
                db,
                facility_id=facility_id,
                medicine_id=batch.medicine_id,
                batch_id=batch.id,
                inventory_record_id=inventory_record_id,
                transaction_ref=None,
                issue_type=IssueType.EXPIRY_CONTRADICTION,
                severity="CRITICAL",
                explanation=(
                    f"Batch {batch.batch_number} has expiry date {batch.expiry_date} "
                    f"on or before manufacturing date {batch.manufacturing_date}."
                ),
                recommended_action=(
                    "Quarantine batch immediately, do not dispense or transfer, and verify "
                    "manufacturer batch certificate before correcting dates."
                ),
                blocks_transfer=True,
            )
            return issue
    return None


def detect_unusual_stock_jump(
    *,
    previous_quantity: int,
    quantity_delta: int,
    transaction_type: str,
    has_supporting_document: bool,
) -> tuple[bool, str]:
    """Check #4: Detect unexplained upward stock jumps without valid receipt documentation."""
    if quantity_delta <= 0:
        return False, ""

    settings = get_settings()
    new_quantity = previous_quantity + quantity_delta

    # Documented receipts with valid supporting documents are legitimate stock inflows.
    if transaction_type == "RECEIPT" and has_supporting_document:
        return False, ""

    meets_delta_floor = quantity_delta >= settings.unusual_jump_min_delta
    if not meets_delta_floor:
        return False, ""

    is_large_relative_jump = (
        previous_quantity == 0
        or new_quantity >= previous_quantity * settings.unusual_jump_multiplier
    )
    if is_large_relative_jump:
        reason = (
            f"Unexplained stock increase from {previous_quantity} to {new_quantity} units "
            f"(+{quantity_delta}) via {transaction_type} without verified receipt documentation."
        )
        return True, reason
    return False, ""


def compute_record_confirmed_transferable(
    record: InventoryRecord,
    *,
    reference_now: Optional[datetime] = None,
    reference_today: Optional[date] = None,
) -> int:
    """Critical Rule: Return confirmed transferable units for a single inventory record.

    Returns 0 if the batch is invalid/expired or the record is stale, quarantined, or invalid.
    """
    settings = get_settings()
    now = _ensure_aware_utc(reference_now or datetime.now(timezone.utc))
    today = reference_today or now.date()

    if not record.is_transferable_confirmed:
        return 0
    if record.verification_status != VerificationStatus.VERIFIED:
        return 0
    if record.batch is None or not record.batch.is_valid:
        return 0
    if record.batch.expiry_date <= today:
        return 0

    last_verified = _ensure_aware_utc(record.last_verified_at)
    if (now - last_verified).days >= settings.stale_inventory_days:
        return 0

    available = record.quantity_on_hand - record.reserved_quantity - record.quarantined_quantity
    return max(0, available)


def get_confirmed_transferable_stock(
    db: Session,
    facility_id: int,
    medicine_id: int,
    *,
    reference_now: Optional[datetime] = None,
) -> dict[str, int]:
    """Aggregate reported vs confirmed transferable stock for a facility + medicine."""
    records = db.execute(
        select(InventoryRecord)
        .options(joinedload(InventoryRecord.batch))
        .where(
            InventoryRecord.facility_id == facility_id,
            InventoryRecord.medicine_id == medicine_id,
        )
    ).scalars().all()

    now = _ensure_aware_utc(reference_now or datetime.now(timezone.utc))
    today = now.date()

    total_reported = 0
    confirmed_transferable = 0
    safety_stock_level = 0

    for rec in records:
        total_reported += rec.quantity_on_hand
        safety_stock_level = max(safety_stock_level, rec.safety_stock_level)
        confirmed_transferable += compute_record_confirmed_transferable(
            rec,
            reference_now=now,
            reference_today=today,
        )

    excluded = max(0, total_reported - confirmed_transferable)
    net_surplus = max(0, confirmed_transferable - safety_stock_level)
    return {
        "total_reported_quantity": total_reported,
        "confirmed_transferable_quantity": confirmed_transferable,
        "excluded_unverified_quantity": excluded,
        "safety_stock_level": safety_stock_level,
        "net_transferable_surplus": net_surplus,
    }


def run_truth_engine_scan(
    db: Session,
    *,
    facility_id: Optional[int] = None,
    reference_now: Optional[datetime] = None,
    actor_user_id: Optional[int] = None,
    actor_role: str = "SYSTEM",
) -> dict:
    """Scan batches and inventory records for Expiry Contradiction and Stale Inventory."""
    settings = get_settings()
    now = _ensure_aware_utc(reference_now or datetime.now(timezone.utc))

    stmt = (
        select(InventoryRecord)
        .options(joinedload(InventoryRecord.batch), joinedload(InventoryRecord.medicine))
        .order_by(InventoryRecord.id)
    )
    if facility_id is not None:
        stmt = stmt.where(InventoryRecord.facility_id == facility_id)

    records = db.execute(stmt).scalars().all()
    new_issues_created = 0
    scanned_batch_ids: set[int] = set()

    for rec in records:
        batch = rec.batch
        if batch is not None:
            scanned_batch_ids.add(batch.id)
            # Check #3: Expiry contradiction
            if batch.expiry_date <= batch.manufacturing_date:
                batch.is_valid = False
                batch.validation_notes = (
                    f"Invalid batch dates: expiry {batch.expiry_date} <= manufacturing {batch.manufacturing_date}."
                )
                rec.verification_status = VerificationStatus.INVALID
                rec.is_transferable_confirmed = False
                _, created = _create_issue_if_not_open(
                    db,
                    facility_id=rec.facility_id,
                    medicine_id=rec.medicine_id,
                    batch_id=batch.id,
                    inventory_record_id=rec.id,
                    transaction_ref=None,
                    issue_type=IssueType.EXPIRY_CONTRADICTION,
                    severity="CRITICAL",
                    explanation=(
                        f"Batch {batch.batch_number} lists expiry date {batch.expiry_date} "
                        f"before or equal to manufacturing date {batch.manufacturing_date}."
                    ),
                    recommended_action=(
                        "Block batch from transfers and dispensing; verify physical label and supplier manifest."
                    ),
                    blocks_transfer=True,
                )
                if created:
                    new_issues_created += 1

        # Check #5: Stale inventory (>= stale_inventory_days)
        age_days = (now - _ensure_aware_utc(rec.last_verified_at)).days
        if age_days >= settings.stale_inventory_days:
            if rec.verification_status not in (VerificationStatus.QUARANTINED, VerificationStatus.INVALID):
                rec.verification_status = VerificationStatus.STALE
            rec.is_transferable_confirmed = False
            severity = "HIGH" if age_days >= settings.stale_inventory_days + 15 else "MEDIUM"
            _, created = _create_issue_if_not_open(
                db,
                facility_id=rec.facility_id,
                medicine_id=rec.medicine_id,
                batch_id=rec.batch_id,
                inventory_record_id=rec.id,
                transaction_ref=None,
                issue_type=IssueType.STALE_INVENTORY,
                severity=severity,
                explanation=(
                    f"Inventory record was last physically verified {age_days} days ago "
                    f"(threshold: {settings.stale_inventory_days} days)."
                ),
                recommended_action=(
                    "Conduct physical shelf count and submit inventory verification before using stock "
                    "for forecasting or outbound transfers."
                ),
                blocks_transfer=True,
            )
            if created:
                new_issues_created += 1

    # Also check orphan invalid batches with no inventory records if scanning whole network
    if facility_id is None:
        all_batches = db.execute(select(MedicineBatch)).scalars().all()
        for batch in all_batches:
            scanned_batch_ids.add(batch.id)
            if batch.expiry_date <= batch.manufacturing_date and batch.is_valid:
                batch.is_valid = False
                batch.validation_notes = (
                    f"Invalid batch dates: expiry {batch.expiry_date} <= manufacturing {batch.manufacturing_date}."
                )

    open_stmt = select(InventoryValidationIssue).where(InventoryValidationIssue.status == "OPEN")
    if facility_id is not None:
        open_stmt = open_stmt.where(InventoryValidationIssue.facility_id == facility_id)
    open_issues = db.execute(open_stmt).scalars().all()

    issues_by_type: dict[str, int] = {}
    for iss in open_issues:
        issues_by_type[iss.issue_type] = issues_by_type.get(iss.issue_type, 0) + 1

    record_audit_event(
        db,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="TRUTH_ENGINE_SCAN",
        entity_type="inventory_validation_issues",
        entity_id=facility_id or "ALL",
        facility_id=facility_id,
        details={
            "records_scanned": len(records),
            "batches_scanned": len(scanned_batch_ids),
            "new_issues_created": new_issues_created,
            "total_open_issues": len(open_issues),
        },
    )
    db.commit()

    return {
        "records_scanned": len(records),
        "batches_scanned": len(scanned_batch_ids),
        "new_issues_created": new_issues_created,
        "total_open_issues": len(open_issues),
        "issues_by_type": issues_by_type,
    }


def resolve_validation_issue(
    db: Session,
    *,
    issue: InventoryValidationIssue,
    resolution_status: str,
    resolution_note: str,
    corrected_quantity: Optional[int],
    actor_user_id: int,
    actor_role: str,
) -> InventoryValidationIssue:
    """Resolve an inventory validation issue and update linked inventory status safely."""
    if issue.issue_type == IssueType.UNUSUAL_STOCK_JUMP and actor_role != "ADMIN":
        raise PermissionError(
            "Only network administrators can clear or dismiss UNUSUAL_STOCK_JUMP quarantine issues."
        )

    now = datetime.now(timezone.utc)
    record: Optional[InventoryRecord] = None
    if issue.inventory_record_id is not None and resolution_status == "RESOLVED":
        record = db.execute(
            select(InventoryRecord)
            .options(joinedload(InventoryRecord.batch))
            .where(InventoryRecord.id == issue.inventory_record_id)
        ).scalar_one_or_none()
        if record is not None and corrected_quantity is not None:
            if corrected_quantity < 0:
                raise ValueError("Corrected quantity cannot be negative.")
            if corrected_quantity < record.reserved_quantity:
                raise ValueError(
                    f"Corrected quantity ({corrected_quantity}) cannot be below active transfer reservation ({record.reserved_quantity})."
                )

    issue.status = resolution_status
    issue.resolution_note = resolution_note
    issue.resolved_by_user_id = actor_user_id
    issue.resolved_at = now

    if record is not None:
        if corrected_quantity is not None:
            record.quantity_on_hand = corrected_quantity
        record.quarantined_quantity = 0
        record.last_verified_at = now
        record.verification_notes = f"Resolved issue #{issue.id}: {resolution_note}"

        # Only mark VERIFIED if the underlying batch is valid and no other OPEN blocking issues remain
        other_open = db.execute(
            select(InventoryValidationIssue).where(
                InventoryValidationIssue.inventory_record_id == record.id,
                InventoryValidationIssue.id != issue.id,
                InventoryValidationIssue.status == "OPEN",
                InventoryValidationIssue.blocks_transfer.is_(True),
            )
        ).scalars().all()

        batch_valid = record.batch is not None and record.batch.is_valid
        if batch_valid and not other_open:
            record.verification_status = VerificationStatus.VERIFIED
            record.is_transferable_confirmed = True
        else:
            if other_open:
                record.quarantined_quantity = record.quantity_on_hand
            record.verification_status = (
                VerificationStatus.INVALID
                if not batch_valid
                else VerificationStatus.QUARANTINED
                if other_open
                else record.verification_status
            )
            record.is_transferable_confirmed = False

    record_audit_event(
        db,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="TRUTH_ENGINE_ISSUE_RESOLVED",
        entity_type="inventory_validation_issue",
        entity_id=issue.id,
        facility_id=issue.facility_id,
        details={
            "issue_type": issue.issue_type,
            "resolution_status": resolution_status,
            "corrected_quantity": corrected_quantity,
            "resolution_note": resolution_note,
        },
    )
    db.commit()
    db.refresh(issue)
    return issue
