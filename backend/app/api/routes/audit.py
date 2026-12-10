"""Admin-only audit log endpoints."""

from typing import Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.rbac import AuthenticatedUser, RoleName, require_roles
from app.models.auth import AuditLog
from app.schemas.auth import AuditLogResponse

router = APIRouter(prefix="/api/v1/audit-logs", tags=["audit"])


@router.get("", response_model=list[AuditLogResponse])
def list_audit_logs(
    action: Optional[str] = Query(default=None),
    facility_id: Optional[int] = Query(default=None, gt=0),
    limit: int = Query(default=100, ge=1, le=500),
    _admin: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN)),
    db: Session = Depends(get_db),
):
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if facility_id is not None:
        stmt = stmt.where(AuditLog.facility_id == facility_id)
    return db.execute(stmt).scalars().all()
