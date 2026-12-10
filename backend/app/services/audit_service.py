"""Structured audit logging for sensitive actions and security events."""

import json
from typing import Any, Optional
from sqlalchemy.orm import Session

from app.models.auth import AuditLog


def record_audit_event(
    db: Session,
    *,
    actor_user_id: Optional[int],
    actor_role: str,
    action: str,
    entity_type: str,
    entity_id: str | int,
    facility_id: Optional[int] = None,
    outcome: str = "SUCCESS",
    details: Optional[dict[str, Any]] = None,
    ip_address: Optional[str] = None,
) -> AuditLog:
    """Append an immutable audit log entry inside the active transaction or session."""
    entry = AuditLog(
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id),
        facility_id=facility_id,
        outcome=outcome,
        details_json=json.dumps(details or {}, default=str),
        ip_address=ip_address,
    )
    db.add(entry)
    return entry
