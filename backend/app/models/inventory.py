"""Inventory records, transactions, consumption history, and Truth Engine validation issues."""

from datetime import date, datetime
from typing import Optional
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, utc_now


class InventoryRecord(Base, TimestampMixin):
    __tablename__ = "inventory_records"
    __table_args__ = (
        UniqueConstraint("facility_id", "batch_id", name="uq_facility_batch_inventory"),
        CheckConstraint("quantity_on_hand >= 0", name="ck_inventory_non_negative_qty"),
        CheckConstraint("reserved_quantity >= 0", name="ck_inventory_non_negative_reserved"),
        CheckConstraint("safety_stock_level >= 0", name="ck_inventory_non_negative_safety"),
        Index("ix_inventory_facility_medicine", "facility_id", "medicine_id"),
        Index("ix_inventory_verification_status", "verification_status", "is_transferable_confirmed"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("healthcare_facilities.id", ondelete="CASCADE"), nullable=False)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id", ondelete="RESTRICT"), nullable=False)
    batch_id: Mapped[int] = mapped_column(ForeignKey("medicine_batches.id", ondelete="RESTRICT"), nullable=False)
    quantity_on_hand: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reserved_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    safety_stock_level: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    last_verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    verification_status: Mapped[str] = mapped_column(String(24), nullable=False, default="VERIFIED")
    is_transferable_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    quarantined_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    verification_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    facility: Mapped["HealthcareFacility"] = relationship(back_populates="inventory_records")
    medicine: Mapped["Medicine"] = relationship()
    batch: Mapped["MedicineBatch"] = relationship(back_populates="inventory_records")
    transactions: Mapped[list["InventoryTransaction"]] = relationship(back_populates="inventory_record")
    validation_issues: Mapped[list["InventoryValidationIssue"]] = relationship(back_populates="inventory_record")


class InventoryTransaction(Base):
    __tablename__ = "inventory_transactions"
    __table_args__ = (
        Index("ix_inv_tx_facility_created", "facility_id", "created_at"),
        Index("ix_inv_tx_record_created", "inventory_record_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    transaction_ref: Mapped[str] = mapped_column(String(96), unique=True, nullable=False, index=True)
    inventory_record_id: Mapped[int] = mapped_column(
        ForeignKey("inventory_records.id", ondelete="CASCADE"),
        nullable=False,
    )
    facility_id: Mapped[int] = mapped_column(ForeignKey("healthcare_facilities.id", ondelete="CASCADE"), nullable=False)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id", ondelete="RESTRICT"), nullable=False)
    batch_id: Mapped[int] = mapped_column(ForeignKey("medicine_batches.id", ondelete="RESTRICT"), nullable=False)
    transaction_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    quantity_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    new_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    has_supporting_document: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    reference_note: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_by_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    inventory_record: Mapped["InventoryRecord"] = relationship(back_populates="transactions")


class ConsumptionHistory(Base):
    __tablename__ = "consumption_history"
    __table_args__ = (
        UniqueConstraint("facility_id", "medicine_id", "usage_date", name="uq_consumption_facility_med_date"),
        CheckConstraint("quantity_consumed >= 0", name="ck_consumption_non_negative"),
        Index("ix_consumption_lookup", "facility_id", "medicine_id", "usage_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("healthcare_facilities.id", ondelete="CASCADE"), nullable=False)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id", ondelete="RESTRICT"), nullable=False)
    usage_date: Mapped[date] = mapped_column(Date, nullable=False)
    quantity_consumed: Mapped[int] = mapped_column(Integer, nullable=False)
    is_synthetic_demo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class InventoryValidationIssue(Base, TimestampMixin):
    __tablename__ = "inventory_validation_issues"
    __table_args__ = (
        Index("ix_validation_issues_status_sev", "status", "severity"),
        Index("ix_validation_issues_facility", "facility_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("healthcare_facilities.id", ondelete="CASCADE"), nullable=False)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id", ondelete="RESTRICT"), nullable=False)
    batch_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("medicine_batches.id", ondelete="SET NULL"),
        nullable=True,
    )
    inventory_record_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("inventory_records.id", ondelete="SET NULL"),
        nullable=True,
    )
    transaction_ref: Mapped[Optional[str]] = mapped_column(String(96), nullable=True, index=True)
    issue_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    recommended_action: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="OPEN")
    blocks_transfer: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    resolved_by_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    resolution_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    facility: Mapped["HealthcareFacility"] = relationship()
    medicine: Mapped["Medicine"] = relationship()
    batch: Mapped[Optional["MedicineBatch"]] = relationship()
    inventory_record: Mapped[Optional["InventoryRecord"]] = relationship(back_populates="validation_issues")
