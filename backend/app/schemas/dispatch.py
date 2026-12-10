"""Pydantic schemas for Transfers and Courier Dispatch workflows."""

from datetime import datetime
from typing import Literal, Optional
from pydantic import BaseModel, Field


class TransferCreateRequest(BaseModel):
    source_facility_id: int = Field(..., gt=0)
    destination_facility_id: int = Field(..., gt=0)
    medicine_id: int = Field(..., gt=0)
    quantity_requested: int = Field(..., gt=0)
    urgency: Literal["CRITICAL", "HIGH", "MODERATE"] = "HIGH"


class TransferReviewRequest(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]
    decision_notes: Optional[str] = Field(default=None, max_length=500)


class TransferResponse(BaseModel):
    id: int
    request_code: str
    source_facility_id: int
    source_facility_name: str
    destination_facility_id: int
    destination_facility_name: str
    medicine_id: int
    medicine_name: str
    batch_id: Optional[int]
    quantity_requested: int
    urgency: str
    status: str
    feasibility_score: Optional[float]
    estimated_distance_km: Optional[float]
    estimated_travel_minutes: Optional[int]
    rationale: Optional[str]
    rejection_reason: Optional[str]
    delivery_job_id: Optional[int] = None
    delivery_job_status: Optional[str] = None
    created_at: datetime


class HandoverOtpResponse(BaseModel):
    transfer_request_id: int
    delivery_job_id: int
    job_code: str
    handover_otp: str
    status: str


class OtpConfirmRequest(BaseModel):
    otp_code: str = Field(..., min_length=4, max_length=12)


class CourierReasonRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class CourierNoteRequest(BaseModel):
    notes: Optional[str] = Field(default=None, max_length=500)


class DeliveryEventResponse(BaseModel):
    id: int
    event_type: str
    notes: Optional[str]
    created_at: datetime


class CourierJobResponse(BaseModel):
    id: int
    job_code: str
    transfer_request_id: int
    status: str
    requires_cold_chain: bool
    requires_controlled_handling: bool
    storage_requirement: str
    medicine_name: str
    package_units: int
    unit: str
    estimated_distance_km: float
    estimated_travel_minutes: int
    pickup_zone: str
    destination_zone: str
    pickup_distance_from_courier_km: float
    reassignment_count: int
    pickup_facility_name: Optional[str] = None
    pickup_address: Optional[str] = None
    pickup_latitude: Optional[float] = None
    pickup_longitude: Optional[float] = None
    destination_facility_name: Optional[str] = None
    destination_address: Optional[str] = None
    destination_latitude: Optional[float] = None
    destination_longitude: Optional[float] = None
    accepted_at: Optional[datetime] = None
    picked_up_at: Optional[datetime] = None
    delivered_at: Optional[datetime] = None
    created_at: datetime
    events: list[DeliveryEventResponse] = Field(default_factory=list)
