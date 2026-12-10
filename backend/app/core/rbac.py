"""Role-based access control (RBAC) dependencies and scope enforcement."""

from dataclasses import dataclass
from typing import Callable, Optional
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.security import decode_access_token
from app.models.auth import User

_bearer_scheme = HTTPBearer(auto_error=False)


class RoleName:
    ADMIN = "ADMIN"
    FACILITY_STAFF = "FACILITY_STAFF"
    COURIER = "COURIER"


@dataclass(frozen=True)
class AuthenticatedUser:
    id: int
    email: str
    full_name: str
    role: str
    facility_id: Optional[int]
    courier_profile_id: Optional[int]


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
) -> AuthenticatedUser:
    """Authenticate Bearer JWT and verify the user exists and is active."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_access_token(credentials.credentials)
        user_id = int(payload["sub"])
        token_ver = int(payload.get("ver", 1))
    except (ValueError, KeyError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.execute(
        select(User)
        .options(joinedload(User.role), joinedload(User.courier_profile))
        .where(User.id == user_id)
    ).scalar_one_or_none()

    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive or no longer exists.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if user.token_version != token_ver:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication session has been revoked. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return AuthenticatedUser(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role.name,
        facility_id=user.facility_id,
        courier_profile_id=user.courier_profile.id if user.courier_profile else None,
    )


def require_roles(*allowed_roles: str) -> Callable[[AuthenticatedUser], AuthenticatedUser]:
    """FastAPI dependency factory enforcing allowed roles."""

    def _checker(current_user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{current_user.role}' is not authorised to access this resource.",
            )
        return current_user

    return _checker


def assert_facility_scope(current_user: AuthenticatedUser, target_facility_id: int) -> None:
    """Ensure non-admin facility staff can only access their own assigned facility."""
    if current_user.role == RoleName.ADMIN:
        return
    if current_user.role == RoleName.FACILITY_STAFF:
        if current_user.facility_id is None or current_user.facility_id != target_facility_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: you are not authorised to access another facility's records.",
            )
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Access denied for this role.",
    )
