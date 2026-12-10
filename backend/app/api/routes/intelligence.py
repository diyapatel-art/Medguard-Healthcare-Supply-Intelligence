"""API endpoints for Predictive Stockout, Expiry/FEFO, Smart Redistribution, and Counterfactuals."""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.rbac import AuthenticatedUser, RoleName, assert_facility_scope, require_roles
from app.schemas.intelligence import (
    CounterfactualRequest,
    CounterfactualResponse,
    ExpiryRiskResponse,
    RedistributionPlanResponse,
    StockoutPredictionResponse,
)
from app.services.counterfactual_service import simulate_counterfactual_decisions
from app.services.expiry_service import analyze_expiry_and_fefo
from app.services.redistribution_service import evaluate_redistribution_options
from app.services.stockout_service import list_stockout_predictions

router = APIRouter(prefix="/api/v1/intelligence", tags=["intelligence"])


@router.get("/stockout-predictions", response_model=list[StockoutPredictionResponse])
def get_stockout_predictions(
    facility_id: Optional[int] = Query(default=None, gt=0),
    medicine_id: Optional[int] = Query(default=None, gt=0),
    risk_category: Optional[str] = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    target_facility_id = facility_id
    if current_user.role == RoleName.FACILITY_STAFF:
        if facility_id is not None:
            assert_facility_scope(current_user, facility_id)
        target_facility_id = current_user.facility_id

    return list_stockout_predictions(
        db,
        facility_id=target_facility_id,
        medicine_id=medicine_id,
        risk_category=risk_category,
    )


@router.get("/expiry-risks", response_model=list[ExpiryRiskResponse])
def get_expiry_risks(
    facility_id: Optional[int] = Query(default=None, gt=0),
    medicine_id: Optional[int] = Query(default=None, gt=0),
    horizon_days: int = Query(default=90, ge=7, le=730),
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    target_facility_id = facility_id
    if current_user.role == RoleName.FACILITY_STAFF:
        if facility_id is not None:
            assert_facility_scope(current_user, facility_id)
        target_facility_id = current_user.facility_id

    return analyze_expiry_and_fefo(
        db,
        facility_id=target_facility_id,
        medicine_id=medicine_id,
        horizon_days=horizon_days,
    )


@router.get("/redistribution-options", response_model=RedistributionPlanResponse)
def get_redistribution_options(
    receiving_facility_id: int = Query(..., gt=0),
    medicine_id: int = Query(..., gt=0),
    requested_quantity: Optional[int] = Query(default=None, gt=0),
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    assert_facility_scope(current_user, receiving_facility_id)
    try:
        return evaluate_redistribution_options(
            db,
            receiving_facility_id=receiving_facility_id,
            medicine_id=medicine_id,
            requested_quantity=requested_quantity,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/counterfactual-decisions", response_model=CounterfactualResponse)
def run_counterfactual_decision_simulator(
    payload: CounterfactualRequest,
    current_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN, RoleName.FACILITY_STAFF)),
    db: Session = Depends(get_db),
):
    assert_facility_scope(current_user, payload.facility_id)
    try:
        return simulate_counterfactual_decisions(
            db,
            facility_id=payload.facility_id,
            medicine_id=payload.medicine_id,
            target_quantity=payload.target_quantity,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
