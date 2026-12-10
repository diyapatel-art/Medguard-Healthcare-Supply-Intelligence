"""Admin-only Supply Network Digital Twin Simulation endpoints."""

import json
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.rbac import AuthenticatedUser, RoleName, require_roles
from app.models.operations import SimulationScenario
from app.schemas.intelligence import NetworkSimulationRequest, NetworkSimulationResponse
from app.services.network_simulation_service import run_network_simulation

router = APIRouter(prefix="/api/v1/simulations", tags=["simulations"])


@router.post("/network", response_model=NetworkSimulationResponse)
def execute_network_simulation(
    payload: NetworkSimulationRequest,
    admin_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN)),
    db: Session = Depends(get_db),
):
    try:
        return run_network_simulation(
            db,
            name=payload.name,
            scenario_type=payload.scenario_type,
            demand_multiplier=payload.demand_multiplier,
            supplier_delay_days=payload.supplier_delay_days,
            disrupted_facility_id=payload.disrupted_facility_id,
            target_facility_ids=payload.target_facility_ids,
            target_medicine_id=payload.target_medicine_id,
            apply_interventions=payload.apply_interventions,
            actor_user_id=admin_user.id,
            actor_role=admin_user.role,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/network", response_model=list[NetworkSimulationResponse])
def list_network_simulations(
    _admin_user: AuthenticatedUser = Depends(require_roles(RoleName.ADMIN)),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(SimulationScenario).order_by(SimulationScenario.created_at.desc(), SimulationScenario.id.desc())
    ).scalars().all()
    results = []
    for row in rows:
        params = json.loads(row.parameters_json)
        res = json.loads(row.results_json)
        results.append(
            {
                "id": row.id,
                "scenario_code": row.scenario_code,
                "name": row.name,
                "scenario_type": row.scenario_type,
                "parameters": params,
                "created_at": row.created_at,
                **res,
            }
        )
    return results
