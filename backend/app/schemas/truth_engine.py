"""Schemas for the Inventory Truth Engine."""

from datetime import datetime
from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, Field


class ValidationIssueResponse(BaseModel):
    id: int
    facility_id: int
    facility_code: str
    facility_name: str
    medicine_id: int
    medicine_code: str
    medicine_name: str
    batch_id: Optional[int]
    batch_number: Optional[str]
    inventory_record_id: Optional[int]
    transaction_ref: Optional[str]
    issue_type: str
    severity: str
    explanation: str
    recommended_action: str
    status: str
    blocks_transfer: bool
    resolution_note: Optional[str]
    created_at: datetime
    resolved_at: Optional[datetime]


class TruthEngineScanRequest(BaseModel):
    facility_id: Optional[int] = Field(default=None, gt=0)


class TruthEngineScanSummary(BaseModel):
    records_scanned: int
    batches_scanned: int
    new_issues_created: int
    total_open_issues: int
    issues_by_type: dict[str, int]


class ResolveIssueRequest(BaseModel):
    resolution_status: Literal["RESOLVED", "ACKNOWLEDGED", "REJECTED"] = "RESOLVED"
    resolution_note: str = Field(..., min_length=5, max_length=500)
    corrected_quantity: Optional[int] = Field(default=None, ge=0)
