"""Medicine catalog and batch models."""

from datetime import date
from typing import Optional
from sqlalchemy import Boolean, Date, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin


class Medicine(Base, TimestampMixin):
    __tablename__ = "medicines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    medicine_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    generic_name: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    dosage_form: Mapped[str] = mapped_column(String(64), nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False, default="units")
    storage_requirement: Mapped[str] = mapped_column(String(32), nullable=False, default="AMBIENT", index=True)
    unit_cost_inr: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)
    is_essential: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    min_shelf_life_days_for_transfer: Mapped[int] = mapped_column(Integer, default=30, nullable=False)

    batches: Mapped[list["MedicineBatch"]] = relationship(back_populates="medicine")


class MedicineBatch(Base, TimestampMixin):
    __tablename__ = "medicine_batches"
    __table_args__ = (
        UniqueConstraint("medicine_id", "batch_number", name="uq_medicine_batch_number"),
        Index("ix_medicine_batches_expiry", "medicine_id", "expiry_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id", ondelete="RESTRICT"), nullable=False)
    supplier_id: Mapped[Optional[int]] = mapped_column(ForeignKey("suppliers.id", ondelete="SET NULL"), nullable=True)
    batch_number: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    manufacturing_date: Mapped[date] = mapped_column(Date, nullable=False)
    expiry_date: Mapped[date] = mapped_column(Date, nullable=False)
    is_valid: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    validation_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    medicine: Mapped["Medicine"] = relationship(back_populates="batches")
    supplier: Mapped[Optional["Supplier"]] = relationship(back_populates="batches")
    inventory_records: Mapped[list["InventoryRecord"]] = relationship(back_populates="batch")
