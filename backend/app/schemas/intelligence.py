"""Pydantic schemas for Stockout, Expiry, Redistribution, Counterfactual, and Network Simulation."""

from datetime import date, datetime
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


class StockoutPredictionResponse(BaseModel):
    facility_id: int
    facility_code: str
    facility_name: str
    medicine_id: int
    medicine_code: str
    medicine_name: str
    unit: str
    storage_requirement: str
    total_reported_quantity: int
    confirmed_available_quantity: int
    excluded_unverified_quantity: int
    incoming_stock_quantity: int
    expected_incoming_quantity: int = 0
    expected_arrival_date: Optional[str] = None
    projected_stock_position: int = 0
    incoming_within_lead_time: int
    incoming_supply_status: str = "NONE"
    incoming_order_disclosures: list[dict[str, Any]] = []
    procurement_scenarios: list[dict[str, Any]] = []
    configured_safety_stock: int
    effective_safety_stock: int
    avg_daily_consumption: float
    demand_std_dev: float
    demand_cv: float
    days_observed: int
    supplier_lead_time_days: int
    supplier_reliability_score: float = 0.90
    data_reliability: str = "RELIABLE"
    uncertainty_level: str = "LOW"
    reorder_point: int
    estimated_days_until_stockout: Optional[float]
    projected_runway_days: Optional[float] = None
    days_until_stockout_without_incoming: Optional[float]
    confirmed_stock_runway_days: Optional[float] = None
    expected_shortage_quantity: Optional[int]
    recommended_procurement_quantity: int
    risk_category: str
    contributing_factors: list[str]
    assumptions: list[str]
    limitations: list[str]


class ExpiryTransferOption(BaseModel):
    target_facility_id: int
    target_facility_code: str
    target_facility_name: str
    recommended_quantity: int
    target_daily_consumption: float
    target_consumable_before_expiry: int
    distance_km: float
    estimated_travel_minutes: int


class ExpiryRiskResponse(BaseModel):
    inventory_record_id: int
    facility_id: int
    facility_code: str
    facility_name: str
    medicine_id: int
    medicine_code: str
    medicine_name: str
    unit: str
    storage_requirement: str
    batch_id: int
    batch_number: str
    expiry_date: date
    days_to_expiry: int
    is_expired: bool
    quantity_on_hand: int
    confirmed_available_quantity: int
    verification_status: str
    avg_daily_consumption: float
    expected_consumption_before_expiry: float
    projected_unused_units_at_expiry: int
    estimated_wastage_value_inr: float
    expiry_risk_level: str
    fefo_priority_rank: Optional[int]
    transfer_feasible: bool
    transfer_recommendations: list[ExpiryTransferOption]
    transfer_rejection_reasons: list[str]
    recommended_action: str


class RedistributionSourceOption(BaseModel):
    source_facility_id: int
    source_facility_code: str
    source_facility_name: str
    recommended_batch_id: int
    recommended_batch_number: str
    batch_expiry_date: date
    days_to_expiry: int
    recommended_quantity: int
    source_confirmed_available_before: int
    source_protected_reserve: int
    source_remaining_after_transfer: int
    excluded_unverified_units: int
    risk_to_supplier: str
    distance_km: float
    estimated_travel_minutes: int
    estimated_transport_cost_inr: float
    feasibility_score: float
    reason_for_recommendation: str


class RejectedSourceOption(BaseModel):
    source_facility_id: int
    source_facility_code: str
    source_facility_name: str
    confirmed_available: int
    excluded_unverified_units: int
    rejection_reason: str


class RedistributionPlanResponse(BaseModel):
    receiving_facility_id: int
    receiving_facility_code: str
    receiving_facility_name: str
    medicine_id: int
    medicine_code: str
    medicine_name: str
    unit: Optional[str] = None
    storage_requirement: str
    receiving_risk_category: str
    receiving_confirmed_stock: Optional[int] = None
    target_quantity: int
    transfer_feasible: bool
    blocking_reason: Optional[str] = None
    recommended_sources: list[RedistributionSourceOption]
    rejected_sources: list[RejectedSourceOption]


class CounterfactualRequest(BaseModel):
    facility_id: int = Field(..., gt=0)
    medicine_id: int = Field(..., gt=0)
    target_quantity: Optional[int] = Field(default=None, gt=0)


class CounterfactualResponse(BaseModel):
    facility_id: int
    facility_code: str
    facility_name: str
    medicine_id: int
    medicine_code: str
    medicine_name: str
    unit: str
    evaluation_horizon_days: int
    current_confirmed_stock: int
    avg_daily_consumption: float
    current_risk_category: str
    recommended_strategy: str
    scenarios: list[dict[str, Any]]
    assumptions: list[str]
    disclaimer: str


class NetworkSimulationRequest(BaseModel):
    name: str = Field(..., min_length=3, max_length=160)
    scenario_type: Literal[
        "DEMAND_SPIKE",
        "SUPPLIER_DELAY",
        "WAREHOUSE_DISRUPTION",
        "MEDICINE_UNAVAILABLE",
        "MULTI_FACILITY_SHORTAGE",
    ]
    demand_multiplier: float = Field(default=1.0, ge=1.0, le=10.0)
    supplier_delay_days: int = Field(default=0, ge=0, le=60)
    disrupted_facility_id: Optional[int] = Field(default=None, gt=0)
    target_facility_ids: Optional[list[int]] = None
    target_medicine_id: Optional[int] = Field(default=None, gt=0)
    apply_interventions: bool = True


class NetworkSimulationResponse(BaseModel):
    id: int
    scenario_code: str
    name: str
    scenario_type: str
    parameters: dict[str, Any]
    created_at: datetime
    baseline_summary: dict[str, Any]
    simulated_no_intervention_summary: dict[str, Any]
    simulated_with_intervention_summary: dict[str, Any]
    shortages_mitigated_count: int
    affected_facilities_count: int
    affected_pairs: list[dict[str, Any]]
    proposed_interventions: list[dict[str, Any]]
    assumptions: list[str]
