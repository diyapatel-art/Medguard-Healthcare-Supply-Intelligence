"""Authentication endpoints."""

from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.core.database import get_db
from app.core.rbac import AuthenticatedUser, get_current_user
from app.core.security import create_access_token, verify_password
from app.models.auth import User
from app.schemas.auth import LoginRequest, TokenResponse, UserProfileResponse
from app.services.audit_service import record_audit_event

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    client_ip = request.client.host if request.client else None
    normalized_email = payload.email.strip().lower()

    user = db.execute(
        select(User)
        .options(joinedload(User.role), joinedload(User.facility), joinedload(User.courier_profile))
        .where(User.email == normalized_email)
    ).scalar_one_or_none()

    if user is None or not user.is_active or not verify_password(payload.password, user.password_hash):
        record_audit_event(
            db,
            actor_user_id=user.id if user else None,
            actor_role=user.role.name if user and user.role else "ANONYMOUS",
            action="AUTH_LOGIN_FAILED",
            entity_type="user",
            entity_id=normalized_email,
            facility_id=user.facility_id if user else None,
            outcome="DENIED",
            ip_address=client_ip,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    user.last_login_at = datetime.now(timezone.utc)
    token = create_access_token(
        subject=str(user.id),
        claims={
            "role": user.role.name,
            "facility_id": user.facility_id,
            "courier_profile_id": user.courier_profile.id if user.courier_profile else None,
            "ver": user.token_version,
        },
    )
    record_audit_event(
        db,
        actor_user_id=user.id,
        actor_role=user.role.name,
        action="AUTH_LOGIN_SUCCESS",
        entity_type="user",
        entity_id=user.id,
        facility_id=user.facility_id,
        outcome="SUCCESS",
        ip_address=client_ip,
    )
    db.commit()

    return TokenResponse(
        access_token=token,
        expires_in_minutes=settings.access_token_expire_minutes,
        user=UserProfileResponse(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=user.role.name,
            facility_id=user.facility_id,
            facility_name=user.facility.name if user.facility else None,
            courier_profile_id=user.courier_profile.id if user.courier_profile else None,
        ),
    )


@router.get("/me", response_model=UserProfileResponse)
def get_me(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user = db.execute(
        select(User).options(joinedload(User.facility)).where(User.id == current_user.id)
    ).scalar_one()
    return UserProfileResponse(
        id=current_user.id,
        email=current_user.email,
        full_name=current_user.full_name,
        role=current_user.role,
        facility_id=current_user.facility_id,
        facility_name=user.facility.name if user.facility else None,
        courier_profile_id=current_user.courier_profile_id,
    )


@router.post("/logout")
def logout(
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Revoke all active JWT tokens for the current user by bumping token_version."""
    db.execute(
        update(User)
        .where(User.id == current_user.id)
        .values(token_version=User.token_version + 1)
    )
    record_audit_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
        action="AUTH_LOGOUT",
        entity_type="user",
        entity_id=current_user.id,
        facility_id=current_user.facility_id,
        outcome="SUCCESS",
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"status": "logged_out"}
