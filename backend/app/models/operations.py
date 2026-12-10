"""Operational models: procurement, transfers, couriers, deliveries, and network simulation."""

from datetime import datetime
from typing import Optional
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, utc_now


class ProcurementOrder(Base, TimestampMixin):
    __tablename__ = "procurement_orders"
    __table_args__ = (
        CheckConstraint("quantity_ordered > 0", name="ck_procurement_positive_qty"),
        Index("ix_procurement_facility_status", "facility_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("healthcare_facilities.id", ondelete="CASCADE"), nullable=False)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id", ondelete="RESTRICT"), nullable=False)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id", ondelete="RESTRICT"), nullable=False)
    quantity_ordered: Mapped[int] = mapped_column(Integer, nullable=False)
    estimated_cost_inr: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    expected_delivery_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ORDERED")
    created_by_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class TransferRequest(Base, TimestampMixin):
    __tablename__ = "transfer_requests"
    __table_args__ = (
        CheckConstraint("quantity_requested > 0", name="ck_transfer_positive_qty"),
        Index("ix_transfer_status", "status", "urgency"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    source_facility_id: Mapped[int] = mapped_column(
        ForeignKey("healthcare_facilities.id", ondelete="RESTRICT"),
        nullable=False,
    )
    destination_facility_id: Mapped[int] = mapped_column(
        ForeignKey("healthcare_facilities.id", ondelete="RESTRICT"),
        nullable=False,
    )
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id", ondelete="RESTRICT"), nullable=False)
    batch_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("medicine_batches.id", ondelete="SET NULL"),
        nullable=True,
    )
    quantity_requested: Mapped[int] = mapped_column(Integer, nullable=False)
    urgency: Mapped[str] = mapped_column(String(24), nullable=False, default="HIGH")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING_APPROVAL")
    feasibility_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    estimated_distance_km: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    estimated_travel_minutes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    rationale: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    rejection_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    requested_by_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    source_facility: Mapped["HealthcareFacility"] = relationship(foreign_keys=[source_facility_id])
    destination_facility: Mapped["HealthcareFacility"] = relationship(foreign_keys=[destination_facility_id])
    medicine: Mapped["Medicine"] = relationship(foreign_keys=[medicine_id])
    batch: Mapped[Optional["MedicineBatch"]] = relationship(foreign_keys=[batch_id])
    approvals: Mapped[list["TransferApproval"]] = relationship(back_populates="transfer_request")
    delivery_job: Mapped[Optional["DeliveryJob"]] = relationship(back_populates="transfer_request", uselist=False)


class TransferApproval(Base):
    __tablename__ = "transfer_approvals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    transfer_request_id: Mapped[int] = mapped_column(
        ForeignKey("transfer_requests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    approved_by_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    decision: Mapped[str] = mapped_column(String(24), nullable=False)
    decision_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    transfer_request: Mapped["TransferRequest"] = relationship(back_populates="approvals")


class CourierProfile(Base, TimestampMixin):
    __tablename__ = "courier_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    courier_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    vehicle_type: Mapped[str] = mapped_column(String(32), nullable=False, default="VAN")
    max_capacity_units: Mapped[int] = mapped_column(Integer, nullable=False, default=500)
    cold_chain_certified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    controlled_substance_certified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    simulated_zone: Mapped[str] = mapped_column(String(64), nullable=False)
    simulated_latitude: Mapped[float] = mapped_column(Float, nullable=False)
    simulated_longitude: Mapped[float] = mapped_column(Float, nullable=False)

    user: Mapped["User"] = relationship(back_populates="courier_profile")
    delivery_jobs: Mapped[list["DeliveryJob"]] = relationship(back_populates="assigned_courier")


class DeliveryJob(Base, TimestampMixin):
    __tablename__ = "delivery_jobs"
    __table_args__ = (
        Index("ix_delivery_jobs_status_courier", "status", "assigned_courier_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    transfer_request_id: Mapped[int] = mapped_column(
        ForeignKey("transfer_requests.id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
    )
    assigned_courier_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("courier_profiles.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OFFERED", index=True)
    requires_cold_chain: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_controlled_handling: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    package_units: Mapped[int] = mapped_column(Integer, nullable=False)
    estimated_distance_km: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    estimated_travel_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    otp_digest: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    otp_salt: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    otp_ciphertext: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    otp_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    otp_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rejected_courier_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    reassignment_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    accepted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    picked_up_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    delivered_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    failure_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    cancelled_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    transfer_request: Mapped["TransferRequest"] = relationship(back_populates="delivery_job")
    assigned_courier: Mapped[Optional["CourierProfile"]] = relationship(back_populates="delivery_jobs")
    events: Mapped[list["DeliveryStatusEvent"]] = relationship(back_populates="delivery_job")


class DeliveryStatusEvent(Base):
    __tablename__ = "delivery_status_events"
    __table_args__ = (Index("ix_delivery_events_job_created", "delivery_job_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    delivery_job_id: Mapped[int] = mapped_column(
        ForeignKey("delivery_jobs.id", ondelete="CASCADE"),
        nullable=False,
    )
    actor_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    delivery_job: Mapped["DeliveryJob"] = relationship(back_populates="events")


class SimulationScenario(Base, TimestampMixin):
    __tablename__ = "simulation_scenarios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scenario_code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    scenario_type: Mapped[str] = mapped_column(String(48), nullable=False)
    parameters_json: Mapped[str] = mapped_column(Text, nullable=False)
    results_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_by_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
