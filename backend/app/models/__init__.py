"""Export all ORM models for SQLAlchemy metadata discovery and Alembic migrations."""

from app.models.base import Base
from app.models.auth import AuditLog, Role, User
from app.models.facility import HealthcareFacility, Supplier
from app.models.medicine import Medicine, MedicineBatch
from app.models.inventory import (
    ConsumptionHistory,
    InventoryRecord,
    InventoryTransaction,
    InventoryValidationIssue,
)
from app.models.operations import (
    CourierProfile,
    DeliveryJob,
    DeliveryStatusEvent,
    ProcurementOrder,
    SimulationScenario,
    TransferApproval,
    TransferRequest,
)

__all__ = [
    "Base",
    "Role",
    "User",
    "AuditLog",
    "HealthcareFacility",
    "Supplier",
    "Medicine",
    "MedicineBatch",
    "InventoryRecord",
    "InventoryTransaction",
    "ConsumptionHistory",
    "InventoryValidationIssue",
    "ProcurementOrder",
    "TransferRequest",
    "TransferApproval",
    "CourierProfile",
    "DeliveryJob",
    "DeliveryStatusEvent",
    "SimulationScenario",
]
