"""Inventory record, batch registration, transaction, and verification schemas."""

from datetime import date, datetime
from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, Field


class BatchCreateRequest(BaseModel):
    medicine_id: int = Field(..., gt=0)
    supplier_id: Optional[int] = Field(default=None, gt=0)
    batch_number: str = Field(..., min_length=2, max_length=64)
    manufacturing_date: date
    expiry_date: date


class InventoryBatchSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    medicine_id: int
    supplier_id: Optional[int] = None
    batch_number: str
    manufacturing_date: date
    expiry_date: date
    is_valid: bool
    validation_notes: Optional[str] = None


class ConsumptionHistoryPoint(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    facility_id: int
    medicine_id: int
    usage_date: date
    quantity_consumed: int
    is_synthetic_demo: bool


class InventoryRecordResponse(BaseModel):
    id: int
    facility_id: int
    facility_code: str
    facility_name: str
    medicine_id: int
    medicine_code: str
    medicine_name: str
    storage_requirement: str
    batch_id: int
    batch_number: str
    manufacturing_date: date
    expiry_date: date
    batch_is_valid: bool
    quantity_on_hand: int
    reserved_quantity: int
    quarantined_quantity: int
    confirmed_transferable_quantity: int
    safety_stock_level: int
    last_verified_at: datetime
    verification_status: str
    is_transferable_confirmed: bool
    verification_notes: Optional[str] = None


class InventoryTransactionCreateRequest(BaseModel):
    transaction_ref: str = Field(..., min_length=3, max_length=96)
    facility_id: int = Field(..., gt=0)
    medicine_id: int = Field(..., gt=0)
    batch_id: int = Field(..., gt=0)
    transaction_type: Literal["RECEIPT", "CONSUMPTION", "ADJUSTMENT"]
    quantity_delta: int = Field(..., description="Signed quantity delta; positive for receipt, negative for consumption")
    has_supporting_document: bool = Field(default=True)
    reference_note: Optional[str] = Field(default=None, max_length=255)


class InventoryTransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    transaction_ref: str
    inventory_record_id: int
    facility_id: int
    medicine_id: int
    batch_id: int
    transaction_type: str
    quantity_delta: int
    previous_quantity: int
    new_quantity: int
    has_supporting_document: bool
    reference_note: Optional[str]
    created_at: datetime
    truth_engine_warnings: list[str] = Field(default_factory=list)


class InventoryVerifyRequest(BaseModel):
    physical_counted_quantity: int = Field(..., ge=0)
    notes: Optional[str] = Field(default=None, max_length=500)


class TransferableAvailabilityResponse(BaseModel):
    facility_id: int
    medicine_id: int
    total_reported_quantity: int
    confirmed_transferable_quantity: int
    excluded_unverified_quantity: int
    safety_stock_level: int
    net_transferable_surplus: int
