"""Facilities and medicine catalog endpoints with RBAC scoping."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.rbac import AuthenticatedUser, RoleName, assert_facility_scope, require_roles
from app.models.facility import HealthcareFacility
from app.models.medicine import Medicine
from app.schemas.facility import FacilityResponse, MedicineResponse

router = APIRouter(prefix="/api/v1", tags=["facilities"])


@router.get("/facilities", response_model=list[FacilityResponse])
def list_facilities(
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    stmt = select(HealthcareFacility).order_by(HealthcareFacility.id)
    if current_user.role == RoleName.FACILITY_STAFF:
        if current_user.facility_id is None:
            return []
        stmt = stmt.where(HealthcareFacility.id == current_user.facility_id)
    return db.execute(stmt).scalars().all()


@router.get("/facilities/{facility_id}", response_model=FacilityResponse)
def get_facility(
    facility_id: int,
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    assert_facility_scope(current_user, facility_id)
    facility = db.execute(
        select(HealthcareFacility).where(HealthcareFacility.id == facility_id)
    ).scalar_one_or_none()
    if facility is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facility not found.")
    return facility


@router.get("/medicines", response_model=list[MedicineResponse])
def list_medicines(
    _current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    return db.execute(select(Medicine).order_by(Medicine.id)).scalars().all()
