"""Inventory Truth Engine endpoints."""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.rbac import AuthenticatedUser, RoleName, assert_facility_scope, require_roles
from app.models.inventory import InventoryValidationIssue
from app.schemas.truth_engine import (
    ResolveIssueRequest,
    TruthEngineScanRequest,
    TruthEngineScanSummary,
    ValidationIssueResponse,
)
from app.services.truth_engine import resolve_validation_issue, run_truth_engine_scan

router = APIRouter(prefix="/api/v1/truth-engine", tags=["truth-engine"])


def _to_issue_response(issue: InventoryValidationIssue) -> ValidationIssueResponse:
    return ValidationIssueResponse(
        id=issue.id,
        facility_id=issue.facility_id,
        facility_code=issue.facility.facility_code,
        facility_name=issue.facility.name,
        medicine_id=issue.medicine_id,
        medicine_code=issue.medicine.medicine_code,
        medicine_name=issue.medicine.name,
        batch_id=issue.batch_id,
        batch_number=issue.batch.batch_number if issue.batch else None,
        inventory_record_id=issue.inventory_record_id,
        transaction_ref=issue.transaction_ref,
        issue_type=issue.issue_type,
        severity=issue.severity,
        explanation=issue.explanation,
        recommended_action=issue.recommended_action,
        status=issue.status,
        blocks_transfer=issue.blocks_transfer,
        resolution_note=issue.resolution_note,
        created_at=issue.created_at,
        resolved_at=issue.resolved_at,
    )


@router.get("/issues", response_model=list[ValidationIssueResponse])
def list_validation_issues(
    facility_id: Optional[int] = Query(default=None, gt=0),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    issue_type: Optional[str] = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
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
        select(InventoryValidationIssue)
        .options(
            joinedload(InventoryValidationIssue.facility),
            joinedload(InventoryValidationIssue.medicine),
            joinedload(InventoryValidationIssue.batch),
        )
        .order_by(InventoryValidationIssue.created_at.desc(), InventoryValidationIssue.id.desc())
    )
    if target_facility_id is not None:
        stmt = stmt.where(InventoryValidationIssue.facility_id == target_facility_id)
    if status_filter:
        stmt = stmt.where(InventoryValidationIssue.status == status_filter)
    if issue_type:
        stmt = stmt.where(InventoryValidationIssue.issue_type == issue_type)

    issues = db.execute(stmt.offset(offset).limit(limit)).scalars().all()
    return [_to_issue_response(iss) for iss in issues]


@router.post("/scan", response_model=TruthEngineScanSummary)
def trigger_truth_engine_scan(
    payload: TruthEngineScanRequest = TruthEngineScanRequest(),
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    target_facility_id = payload.facility_id
    if current_user.role == RoleName.FACILITY_STAFF:
        if target_facility_id is not None:
            assert_facility_scope(current_user, target_facility_id)
        target_facility_id = current_user.facility_id

    summary = run_truth_engine_scan(
        db,
        facility_id=target_facility_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    return TruthEngineScanSummary(**summary)


@router.post("/issues/{issue_id}/resolve", response_model=ValidationIssueResponse)
def resolve_issue(
    issue_id: int,
    payload: ResolveIssueRequest,
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    issue = db.execute(
        select(InventoryValidationIssue)
        .options(
            joinedload(InventoryValidationIssue.facility),
            joinedload(InventoryValidationIssue.medicine),
            joinedload(InventoryValidationIssue.batch),
        )
        .where(InventoryValidationIssue.id == issue_id)
    ).scalar_one_or_none()
    if issue is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Validation issue not found.")

    assert_facility_scope(current_user, issue.facility_id)
    try:
        updated = resolve_validation_issue(
            db,
            issue=issue,
            resolution_status=payload.resolution_status,
            resolution_note=payload.resolution_note,
            corrected_quantity=payload.corrected_quantity,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _to_issue_response(updated)
