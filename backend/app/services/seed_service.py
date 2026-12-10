"""Deterministic synthetic healthcare network seeder for MEDGUARD demonstration.

NOTE: All facilities, suppliers, medicines, batches, consumption figures, and courier
profiles seeded here are 100% synthetic demonstration data.
"""

from datetime import date, datetime, timedelta, timezone
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.rbac import RoleName
from app.core.security import hash_password
from app.models.auth import AuditLog, Role, User
from app.models.facility import HealthcareFacility, Supplier
from app.models.inventory import (
    ConsumptionHistory,
    InventoryRecord,
    InventoryTransaction,
    InventoryValidationIssue,
)
from app.models.medicine import Medicine, MedicineBatch
from app.models.operations import (
    CourierProfile,
    DeliveryJob,
    DeliveryStatusEvent,
    ProcurementOrder,
    SimulationScenario,
    TransferApproval,
    TransferRequest,
)
from app.services.inventory_service import record_inventory_transaction
from app.services.truth_engine import run_truth_engine_scan


DEFAULT_DEMO_PASSWORD = "MedGuard#Demo2026"


def seed_synthetic_network(db: Session, *, demo_password: str = DEFAULT_DEMO_PASSWORD) -> dict[str, int]:
    """Idempotently seed roles, facilities, users, medicines, inventory, consumption, and anomalies."""
    existing_admin = db.execute(select(User).where(User.email == "admin@medguard.demo")).scalar_one_or_none()
    if existing_admin is not None:
        return {"status_already_seeded": 1}

    now = datetime.now(timezone.utc)
    today = now.date()

    # 1. Roles
    roles = {
        RoleName.ADMIN: Role(name=RoleName.ADMIN, description="Network Supply Command Administrator"),
        RoleName.FACILITY_STAFF: Role(name=RoleName.FACILITY_STAFF, description="Healthcare Facility Pharmacist / Manager"),
        RoleName.COURIER: Role(name=RoleName.COURIER, description="Emergency Medicine Dispatch Courier"),
    }
    db.add_all(roles.values())
    db.flush()

    # 2. Facilities (Synthetic regional district network around a sample metro/rural cluster)
    facilities_data = [
        {
            "facility_code": "HUB-CENTRAL-01",
            "name": "Central Regional Medical Warehouse [SYNTHETIC]",
            "facility_type": "WAREHOUSE",
            "district": "Central District",
            "region_zone": "Central Hub",
            "address_summary": "Plot 14, Regional Health Logistics Park (Simulated)",
            "latitude": 12.9716,
            "longitude": 77.5946,
            "cold_chain_capable": True,
            "storage_capacity_units": 50000,
        },
        {
            "facility_code": "DH-NORTH-01",
            "name": "Northview District Hospital [SYNTHETIC]",
            "facility_type": "DISTRICT_HOSPITAL",
            "district": "Central District",
            "region_zone": "North Zone",
            "address_summary": "Sector 4, Northview Medical Campus (Simulated)",
            "latitude": 13.0358,
            "longitude": 77.5970,
            "cold_chain_capable": True,
            "storage_capacity_units": 18000,
        },
        {
            "facility_code": "CHC-WEST-01",
            "name": "Westgate Community Health Centre [SYNTHETIC]",
            "facility_type": "CHC",
            "district": "Central District",
            "region_zone": "West Zone",
            "address_summary": "Westgate Main Road, Block B (Simulated)",
            "latitude": 12.9698,
            "longitude": 77.5100,
            "cold_chain_capable": True,
            "storage_capacity_units": 8000,
        },
        {
            "facility_code": "PHC-EAST-01",
            "name": "Eastside Primary Health Centre [SYNTHETIC]",
            "facility_type": "PHC",
            "district": "Central District",
            "region_zone": "East Zone",
            "address_summary": "Eastside Gram Panchayat Clinic (Simulated)",
            "latitude": 12.9784,
            "longitude": 77.6908,
            "cold_chain_capable": False,
            "storage_capacity_units": 3500,
        },
        {
            "facility_code": "PHC-SOUTH-01",
            "name": "Southvalley Primary Health Centre [SYNTHETIC]",
            "facility_type": "PHC",
            "district": "Central District",
            "region_zone": "South Zone",
            "address_summary": "Southvalley Rural Health Post (Simulated)",
            "latitude": 12.8996,
            "longitude": 77.5850,
            "cold_chain_capable": False,
            "storage_capacity_units": 3000,
        },
    ]
    facilities: dict[str, HealthcareFacility] = {}
    for item in facilities_data:
        fac = HealthcareFacility(**item, is_synthetic_demo=True, is_active=True)
        db.add(fac)
        facilities[item["facility_code"]] = fac
    db.flush()

    # 3. Users & Courier Profiles
    pw_hash = hash_password(demo_password)
    users_data = [
        ("admin@medguard.demo", "Dr. Kavya Nair (Command Admin)", RoleName.ADMIN, None),
        ("staff.dhnorth@medguard.demo", "Rohan Deshmukh (Northview Pharmacist)", RoleName.FACILITY_STAFF, facilities["DH-NORTH-01"].id),
        ("staff.chcwest@medguard.demo", "Ananya Iyer (Westgate CHC Pharmacist)", RoleName.FACILITY_STAFF, facilities["CHC-WEST-01"].id),
        ("staff.phceast@medguard.demo", "Suresh Patel (Eastside PHC Officer)", RoleName.FACILITY_STAFF, facilities["PHC-EAST-01"].id),
        ("staff.phcsouth@medguard.demo", "Lakshmi Rao (Southvalley PHC Officer)", RoleName.FACILITY_STAFF, facilities["PHC-SOUTH-01"].id),
        ("courier.arjun@medguard.demo", "Arjun Verma (Cold-Chain Van)", RoleName.COURIER, None),
        ("courier.meera@medguard.demo", "Meera Krishnan (Rapid Ambient)", RoleName.COURIER, None),
        ("courier.ravi@medguard.demo", "Ravi Shankar (Heavy Cold-Chain)", RoleName.COURIER, None),
    ]
    users: dict[str, User] = {}
    for email, full_name, role_name, fac_id in users_data:
        user = User(
            email=email,
            full_name=full_name,
            password_hash=pw_hash,
            role_id=roles[role_name].id,
            facility_id=fac_id,
            is_active=True,
        )
        db.add(user)
        users[email] = user
    db.flush()

    couriers_data = [
        ("courier.arjun@medguard.demo", "COUR-01", "COLD_CHAIN_VAN", 800, True, False, "North-Central", 13.0050, 77.5900),
        ("courier.meera@medguard.demo", "COUR-02", "MOTORBIKE_BOX", 250, False, False, "East-Central", 12.9750, 77.6400),
        ("courier.ravi@medguard.demo", "COUR-03", "REFRIGERATED_TRUCK", 2000, True, True, "South-West", 12.9300, 77.5500),
    ]
    for email, code, vehicle, cap, cold, ctrl, zone, lat, lon in couriers_data:
        db.add(
            CourierProfile(
                user_id=users[email].id,
                courier_code=code,
                vehicle_type=vehicle,
                max_capacity_units=cap,
                cold_chain_certified=cold,
                controlled_substance_certified=ctrl,
                is_available=True,
                simulated_zone=zone,
                simulated_latitude=lat,
                simulated_longitude=lon,
            )
        )
    db.flush()

    # 4. Suppliers
    suppliers = {
        "SUP-APEX-01": Supplier(
            supplier_code="SUP-APEX-01",
            name="Apex Essential Generics [SYNTHETIC]",
            average_lead_time_days=4,
            reliability_score=0.94,
            supports_cold_chain=False,
        ),
        "SUP-CRYO-02": Supplier(
            supplier_code="SUP-CRYO-02",
            name="CryoMed Cold Logistics [SYNTHETIC]",
            average_lead_time_days=6,
            reliability_score=0.91,
            supports_cold_chain=True,
        ),
        "SUP-STATE-03": Supplier(
            supplier_code="SUP-STATE-03",
            name="State Essential Drug Depot [SYNTHETIC]",
            average_lead_time_days=5,
            reliability_score=0.89,
            supports_cold_chain=True,
        ),
    }
    db.add_all(suppliers.values())
    db.flush()

    # 5. Essential Medicines
    medicines_data = [
        ("MED-INS-01", "Insulin Glargine 100 IU/mL", "Insulin Glargine", "Endocrine", "Injection Vial", "vials", "COLD_CHAIN", 420.0, 45),
        ("MED-OXY-02", "Oxytocin 10 IU/mL", "Oxytocin", "Maternal Health", "Ampoule", "ampoules", "COLD_CHAIN", 38.0, 30),
        ("MED-AMX-03", "Amoxicillin 500mg", "Amoxicillin", "Antibiotic", "Capsule", "capsules", "AMBIENT", 6.5, 30),
        ("MED-ORS-04", "Oral Rehydration Salts (WHO)", "ORS", "Gastrointestinal", "Sachet", "sachets", "AMBIENT", 8.0, 30),
        ("MED-PCM-05", "Paracetamol 500mg", "Acetaminophen", "Analgesic", "Tablet", "tablets", "AMBIENT", 2.0, 30),
        ("MED-MET-06", "Metformin 500mg", "Metformin HCl", "Chronic Care", "Tablet", "tablets", "AMBIENT", 3.5, 30),
        ("MED-CEF-07", "Ceftriaxone 1g", "Ceftriaxone Sodium", "Critical Care", "Injection Vial", "vials", "AMBIENT", 65.0, 30),
        ("MED-SAL-08", "Salbutamol 100mcg Inhaler", "Salbutamol", "Respiratory", "MDI Inhaler", "inhalers", "AMBIENT", 145.0, 45),
    ]
    medicines: dict[str, Medicine] = {}
    for code, name, generic, cat, form, unit, storage, cost, min_shelf in medicines_data:
        med = Medicine(
            medicine_code=code,
            name=name,
            generic_name=generic,
            category=cat,
            dosage_form=form,
            unit=unit,
            storage_requirement=storage,
            unit_cost_inr=cost,
            is_essential=True,
            min_shelf_life_days_for_transfer=min_shelf,
        )
        db.add(med)
        medicines[code] = med
    db.flush()

    # 6. Medicine Batches (including 1 intentional Expiry Contradiction batch)
    batches_data = [
        ("B-INS-26A", "MED-INS-01", "SUP-CRYO-02", today - timedelta(days=90), today + timedelta(days=270), True),
        ("B-OXY-26A", "MED-OXY-02", "SUP-CRYO-02", today - timedelta(days=120), today + timedelta(days=38), True),  # Near-expiry for Expiry Intelligence
        ("B-AMX-26A", "MED-AMX-03", "SUP-APEX-01", today - timedelta(days=60), today + timedelta(days=300), True),
        ("B-AMX-26B", "MED-AMX-03", "SUP-STATE-03", today - timedelta(days=330), today + timedelta(days=28), True),  # Near-expiry surplus
        ("B-ORS-26A", "MED-ORS-04", "SUP-APEX-01", today - timedelta(days=45), today + timedelta(days=400), True),
        ("B-PCM-26A", "MED-PCM-05", "SUP-APEX-01", today - timedelta(days=80), today + timedelta(days=500), True),
        ("B-MET-26A", "MED-MET-06", "SUP-STATE-03", today - timedelta(days=100), today + timedelta(days=320), True),
        ("B-CEF-26A", "MED-CEF-07", "SUP-STATE-03", today - timedelta(days=50), today + timedelta(days=250), True),
        ("B-SAL-BAD", "MED-SAL-08", "SUP-APEX-01", date(2026, 6, 15), date(2025, 11, 1), True),  # Expiry Contradiction!
        ("B-SAL-26A", "MED-SAL-08", "SUP-APEX-01", today - timedelta(days=40), today + timedelta(days=420), True),
    ]
    batches: dict[str, MedicineBatch] = {}
    for b_num, med_code, sup_code, mfg, exp, is_val in batches_data:
        batch = MedicineBatch(
            medicine_id=medicines[med_code].id,
            supplier_id=suppliers[sup_code].id,
            batch_number=b_num,
            manufacturing_date=mfg,
            expiry_date=exp,
            is_valid=is_val,
        )
        db.add(batch)
        batches[b_num] = batch
    db.flush()

    # 7. Inventory Records (verified stocks + intentional stale record)
    inventory_specs = [
        # Central Warehouse surplus
        ("HUB-CENTRAL-01", "MED-INS-01", "B-INS-26A", 320, 80, 2),
        ("HUB-CENTRAL-01", "MED-OXY-02", "B-OXY-26A", 450, 60, 2),
        ("HUB-CENTRAL-01", "MED-AMX-03", "B-AMX-26A", 2400, 300, 1),
        ("HUB-CENTRAL-01", "MED-ORS-04", "B-ORS-26A", 3200, 400, 1),
        ("HUB-CENTRAL-01", "MED-CEF-07", "B-CEF-26A", 600, 100, 2),
        ("HUB-CENTRAL-01", "MED-SAL-08", "B-SAL-26A", 220, 40, 3),
        # Northview District Hospital (strong verified surplus on Amoxicillin & Insulin)
        ("DH-NORTH-01", "MED-INS-01", "B-INS-26A", 180, 40, 3),
        ("DH-NORTH-01", "MED-AMX-03", "B-AMX-26A", 950, 150, 2),
        ("DH-NORTH-01", "MED-AMX-03", "B-AMX-26B", 420, 50, 2),
        ("DH-NORTH-01", "MED-ORS-04", "B-ORS-26A", 800, 120, 3),
        ("DH-NORTH-01", "MED-PCM-05", "B-PCM-26A", 1800, 250, 2),
        ("DH-NORTH-01", "MED-CEF-07", "B-CEF-26A", 210, 45, 2),
        # CHC West (has a valid ORS surplus and an intentional Expiry Contradiction batch of Salbutamol)
        ("CHC-WEST-01", "MED-OXY-02", "B-OXY-26A", 90, 25, 4),
        ("CHC-WEST-01", "MED-ORS-04", "B-ORS-26A", 650, 100, 3),
        ("CHC-WEST-01", "MED-MET-06", "B-MET-26A", 700, 120, 4),
        ("CHC-WEST-01", "MED-SAL-08", "B-SAL-BAD", 140, 20, 5),  # Expiry contradiction!
        # PHC East (Critical low Amoxicillin + ORS, plus intentional Unusual Stock Jump on Paracetamol)
        ("PHC-EAST-01", "MED-AMX-03", "B-AMX-26A", 36, 60, 1),  # Low stock!
        ("PHC-EAST-01", "MED-ORS-04", "B-ORS-26A", 42, 80, 1),  # Low stock!
        ("PHC-EAST-01", "MED-PCM-05", "B-PCM-26A", 20, 60, 1),  # Baseline before unexplained jump tx
        ("PHC-EAST-01", "MED-CEF-07", "B-CEF-26A", 18, 25, 2),  # Low critical care stock
        # PHC South (Stale inventory record on Metformin = 38 days old!)
        ("PHC-SOUTH-01", "MED-AMX-03", "B-AMX-26A", 240, 50, 4),
        ("PHC-SOUTH-01", "MED-ORS-04", "B-ORS-26A", 310, 60, 5),
        ("PHC-SOUTH-01", "MED-MET-06", "B-MET-26A", 480, 80, 38),  # Stale 38 days!
    ]

    records_by_key: dict[tuple[str, str], InventoryRecord] = {}
    for fac_code, med_code, batch_num, qty, safety, days_ago in inventory_specs:
        rec = InventoryRecord(
            facility_id=facilities[fac_code].id,
            medicine_id=medicines[med_code].id,
            batch_id=batches[batch_num].id,
            quantity_on_hand=qty,
            reserved_quantity=0,
            safety_stock_level=safety,
            last_verified_at=now - timedelta(days=days_ago),
            verification_status="VERIFIED",
            is_transferable_confirmed=True,
        )
        db.add(rec)
        records_by_key[(fac_code, batch_num)] = rec
    db.flush()

    # Seed initial baseline receipt transactions for clean records
    for idx, ((fac_code, batch_num), rec) in enumerate(records_by_key.items(), start=1):
        db.add(
            InventoryTransaction(
                transaction_ref=f"SEED-INIT-{idx:03d}",
                inventory_record_id=rec.id,
                facility_id=rec.facility_id,
                medicine_id=rec.medicine_id,
                batch_id=rec.batch_id,
                transaction_type="RECEIPT",
                quantity_delta=rec.quantity_on_hand,
                previous_quantity=0,
                new_quantity=rec.quantity_on_hand,
                has_supporting_document=True,
                reference_note="Synthetic baseline stock initialization",
                created_by_user_id=users["admin@medguard.demo"].id,
                created_at=rec.last_verified_at,
            )
        )
    db.flush()

    # Trigger Check #4 (Unusual Stock Jump): PHC-EAST-01 Paracetamol jumps 20 -> 900 (+880) without receipt doc
    record_inventory_transaction(
        db,
        transaction_ref="SEED-ANOMALY-JUMP-001",
        facility_id=facilities["PHC-EAST-01"].id,
        medicine_id=medicines["MED-PCM-05"].id,
        batch_id=batches["B-PCM-26A"].id,
        transaction_type="ADJUSTMENT",
        quantity_delta=880,
        has_supporting_document=False,
        reference_note="Unverified manual sync spike (synthetic anomaly)",
        actor_user_id=users["staff.phceast@medguard.demo"].id,
        actor_role=RoleName.FACILITY_STAFF,
    )

    # 8. 30-day synthetic consumption history for predictive stockout foundation
    daily_rates = {
        ("DH-NORTH-01", "MED-INS-01"): 5,
        ("DH-NORTH-01", "MED-AMX-03"): 28,
        ("DH-NORTH-01", "MED-ORS-04"): 22,
        ("DH-NORTH-01", "MED-CEF-07"): 6,
        ("CHC-WEST-01", "MED-OXY-02"): 4,
        ("CHC-WEST-01", "MED-ORS-04"): 14,
        ("CHC-WEST-01", "MED-MET-06"): 18,
        ("PHC-EAST-01", "MED-AMX-03"): 18,
        ("PHC-EAST-01", "MED-ORS-04"): 21,
        ("PHC-EAST-01", "MED-PCM-05"): 20,
        ("PHC-EAST-01", "MED-CEF-07"): 5,
        ("PHC-SOUTH-01", "MED-AMX-03"): 10,
        ("PHC-SOUTH-01", "MED-ORS-04"): 12,
        ("PHC-SOUTH-01", "MED-MET-06"): 14,
    }
    for (fac_code, med_code), base_rate in daily_rates.items():
        fac_id = facilities[fac_code].id
        med_id = medicines[med_code].id
        for offset in range(1, 31):
            # Deterministic small realistic variation (-2 to +2 around base_rate)
            jitter = ((offset * 7 + fac_id + med_id) % 5) - 2
            qty = max(1, base_rate + jitter)
            db.add(
                ConsumptionHistory(
                    facility_id=fac_id,
                    medicine_id=med_id,
                    usage_date=today - timedelta(days=offset),
                    quantity_consumed=qty,
                    is_synthetic_demo=True,
                )
            )
    db.flush()

    # 9. Run Truth Engine scan to flag Expiry Contradiction & Stale Inventory
    scan_summary = run_truth_engine_scan(
        db,
        actor_user_id=users["admin@medguard.demo"].id,
        actor_role="SYSTEM",
    )

    return {
        "facilities": len(facilities),
        "users": len(users),
        "medicines": len(medicines),
        "batches": len(batches),
        "inventory_records": len(records_by_key),
        "open_truth_issues": scan_summary["total_open_issues"],
    }


def reset_synthetic_network(db: Session, *, demo_password: str = DEFAULT_DEMO_PASSWORD) -> dict[str, int]:
    """Safely clear contaminated demo/QA rows in non-production DBs and re-seed cleanly."""
    if get_settings().env.lower() == "production":
        raise RuntimeError("Refusing to reset demo data when MEDGUARD_ENV=production.")

    for model in (
        DeliveryStatusEvent,
        DeliveryJob,
        TransferApproval,
        TransferRequest,
        ProcurementOrder,
        SimulationScenario,
        InventoryValidationIssue,
        InventoryTransaction,
        ConsumptionHistory,
        InventoryRecord,
        MedicineBatch,
        Medicine,
        Supplier,
        CourierProfile,
        AuditLog,
        User,
        Role,
        HealthcareFacility,
    ):
        db.execute(delete(model))
    db.flush()
    return seed_synthetic_network(db, demo_password=demo_password)
