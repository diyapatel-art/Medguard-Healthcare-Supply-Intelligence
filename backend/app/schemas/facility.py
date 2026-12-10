"""Healthcare facility and medicine schemas."""

from pydantic import BaseModel, ConfigDict


class FacilityResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    facility_code: str
    name: str
    facility_type: str
    district: str
    region_zone: str
    address_summary: str
    latitude: float
    longitude: float
    cold_chain_capable: bool
    storage_capacity_units: int
    is_synthetic_demo: bool
    is_active: bool


class MedicineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    medicine_code: str
    name: str
    generic_name: str
    category: str
    dosage_form: str
    unit: str
    storage_requirement: str
    unit_cost_inr: float
    is_essential: bool
    min_shelf_life_days_for_transfer: int
