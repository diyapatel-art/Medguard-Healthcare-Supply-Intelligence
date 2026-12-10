"""Healthcare facility and supplier models."""

from typing import Optional
from sqlalchemy import Boolean, Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin


class HealthcareFacility(Base, TimestampMixin):
    __tablename__ = "healthcare_facilities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    facility_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    facility_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    district: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    region_zone: Mapped[str] = mapped_column(String(64), nullable=False)
    address_summary: Mapped[str] = mapped_column(String(255), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    cold_chain_capable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    storage_capacity_units: Mapped[int] = mapped_column(Integer, default=5000, nullable=False)
    contact_phone: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    is_synthetic_demo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    staff_users: Mapped[list["User"]] = relationship(back_populates="facility")
    inventory_records: Mapped[list["InventoryRecord"]] = relationship(back_populates="facility")


class Supplier(Base, TimestampMixin):
    __tablename__ = "suppliers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    supplier_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    average_lead_time_days: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    reliability_score: Mapped[float] = mapped_column(Float, default=0.92, nullable=False)
    supports_cold_chain: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_synthetic_demo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    batches: Mapped[list["MedicineBatch"]] = relationship(back_populates="supplier")
