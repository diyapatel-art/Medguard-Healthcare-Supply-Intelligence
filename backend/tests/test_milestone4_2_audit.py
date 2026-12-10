"""Milestone 4.2 Adversarial Audit Regression Tests."""

from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.facility import HealthcareFacility, Supplier
from app.models.inventory import ConsumptionHistory, InventoryRecord
from app.models.medicine import Medicine, MedicineBatch
from app.services.counterfactual_service import simulate_counterfactual_decisions
from app.services.stockout_service import (
    build_stockout_batch_context,
    predict_facility_medicine_stockout,
)


def test_facility_reporting_outage_does_not_dilute_burn_via_zero_padding(db_session: Session):
    """A 14-day reporting blackout must NOT be padded with fake 0s that halve burn rate."""
    now = datetime(2026, 7, 1, 10, 0, tzinfo=timezone.utc)
    today = now.date()

    sup = Supplier(
        supplier_code="SUP-M42-OUT",
        name="Outage Test Supplier",
        average_lead_time_days=4,
        reliability_score=0.95,
        supports_cold_chain=True,
        is_active=True,
    )
    fac = HealthcareFacility(
        facility_code="FAC-M42-OUT",
        name="Outage Clinic [SYNTHETIC]",
        facility_type="PHC",
        district="Audit",
        region_zone="Z1",
        address_summary="Synthetic",
        latitude=12.95,
        longitude=77.59,
        cold_chain_capable=True,
        storage_capacity_units=5000,
        is_synthetic_demo=True,
        is_active=True,
    )
    med = Medicine(
        medicine_code="MED-M42-OUT",
        name="Audit Antibiotic",
        generic_name="Amoxicillin",
        category="Essential",
        dosage_form="Capsule",
        unit="capsules",
        storage_requirement="AMBIENT",
        unit_cost_inr=8.0,
        is_essential=True,
        min_shelf_life_days_for_transfer=30,
    )
    db_session.add_all([sup, fac, med])
    db_session.flush()

    batch = MedicineBatch(
        medicine_id=med.id,
        supplier_id=sup.id,
        batch_number="B-M42-OUT",
        manufacturing_date=today - timedelta(days=90),
        expiry_date=today + timedelta(days=180),
        is_valid=True,
    )
    db_session.add(batch)
    db_session.flush()

    db_session.add(
        InventoryRecord(
            facility_id=fac.id,
            medicine_id=med.id,
            batch_id=batch.id,
            quantity_on_hand=180,
            safety_stock_level=40,
            last_verified_at=now - timedelta(days=14),
            verification_status="VERIFIED",
            is_transferable_confirmed=True,
        )
    )
    # 16 days at 30/day followed by 14-day complete silence (days 1..14 missing)
    for d_off in range(15, 31):
        db_session.add(
            ConsumptionHistory(
                facility_id=fac.id,
                medicine_id=med.id,
                usage_date=today - timedelta(days=d_off),
                quantity_consumed=30,
            )
        )
    db_session.commit()

    pred = predict_facility_medicine_stockout(db_session, facility=fac, medicine=med, reference_now=now)
    ctx = build_stockout_batch_context(db_session, reference_now=now)
    pred_batch = predict_facility_medicine_stockout(
        db_session, facility=fac, medicine=med, reference_now=now, context=ctx
    )

    assert pred["avg_daily_consumption"] == 30.0
    assert pred["estimated_days_until_stockout"] == 6.0
    assert pred["risk_category"] == "HIGH"
    assert pred["data_reliability"] == "REPORTING_GAP"
    assert pred["uncertainty_level"] == "HIGH"
    assert pred_batch["avg_daily_consumption"] == pred["avg_daily_consumption"]
    assert pred_batch["data_reliability"] == pred["data_reliability"]
    assert pred_batch["risk_category"] == pred["risk_category"]


def test_delayed_sync_vs_genuine_explicit_zero_demand(db_session: Session):
    """Delayed sync + unlogged trailing gap must warn DELAYED_SYNC; explicit zero logs keep intermittent cadence."""
    now = datetime(2026, 7, 1, 10, 0, tzinfo=timezone.utc)
    today = now.date()

    sup = Supplier(
        supplier_code="SUP-M42-SYNC",
        name="Sync Supplier",
        average_lead_time_days=4,
        reliability_score=0.95,
        supports_cold_chain=True,
        is_active=True,
    )
    fac_sync = HealthcareFacility(
        facility_code="FAC-M42-SYNC",
        name="Delayed Sync Clinic [SYNTHETIC]",
        facility_type="PHC",
        district="Audit",
        region_zone="Z1",
        address_summary="Synthetic",
        latitude=12.95,
        longitude=77.59,
        cold_chain_capable=True,
        storage_capacity_units=5000,
        is_synthetic_demo=True,
        is_active=True,
    )
    fac_zero = HealthcareFacility(
        facility_code="FAC-M42-ZERO",
        name="Explicit Zero Clinic [SYNTHETIC]",
        facility_type="PHC",
        district="Audit",
        region_zone="Z1",
        address_summary="Synthetic",
        latitude=12.96,
        longitude=77.60,
        cold_chain_capable=True,
        storage_capacity_units=5000,
        is_synthetic_demo=True,
        is_active=True,
    )
    med = Medicine(
        medicine_code="MED-M42-SYNC",
        name="Audit Sync Med",
        generic_name="Paracetamol",
        category="Essential",
        dosage_form="Tablet",
        unit="tablets",
        storage_requirement="AMBIENT",
        unit_cost_inr=2.0,
        is_essential=True,
        min_shelf_life_days_for_transfer=30,
    )
    db_session.add_all([sup, fac_sync, fac_zero, med])
    db_session.flush()

    batch = MedicineBatch(
        medicine_id=med.id,
        supplier_id=sup.id,
        batch_number="B-M42-SYNC",
        manufacturing_date=today - timedelta(days=90),
        expiry_date=today + timedelta(days=180),
        is_valid=True,
    )
    db_session.add(batch)
    db_session.flush()

    # Clinic 1: delayed 9d sync + 4 trailing missing days (no explicit zeros)
    db_session.add(
        InventoryRecord(
            facility_id=fac_sync.id,
            medicine_id=med.id,
            batch_id=batch.id,
            quantity_on_hand=110,
            safety_stock_level=44,
            last_verified_at=now - timedelta(days=9),
            verification_status="VERIFIED",
            is_transferable_confirmed=True,
        )
    )
    for d_off in range(5, 31):
        db_session.add(
            ConsumptionHistory(
                facility_id=fac_sync.id,
                medicine_id=med.id,
                usage_date=today - timedelta(days=d_off),
                quantity_consumed=22,
            )
        )

    # Clinic 2: genuine explicit 0-demand rows logged with fresh 1d shelf verification
    db_session.add(
        InventoryRecord(
            facility_id=fac_zero.id,
            medicine_id=med.id,
            batch_id=batch.id,
            quantity_on_hand=140,
            safety_stock_level=12,
            last_verified_at=now - timedelta(days=1),
            verification_status="VERIFIED",
            is_transferable_confirmed=True,
        )
    )
    for d_off in range(1, 31):
        db_session.add(
            ConsumptionHistory(
                facility_id=fac_zero.id,
                medicine_id=med.id,
                usage_date=today - timedelta(days=d_off),
                quantity_consumed=30 if d_off % 5 == 0 else 0,
            )
        )
    db_session.commit()

    pred_sync = predict_facility_medicine_stockout(db_session, facility=fac_sync, medicine=med, reference_now=now)
    pred_zero = predict_facility_medicine_stockout(db_session, facility=fac_zero, medicine=med, reference_now=now)

    assert pred_sync["avg_daily_consumption"] == 22.0
    assert pred_sync["data_reliability"] == "DELAYED_SYNC"
    assert pred_sync["uncertainty_level"] == "HIGH"
    assert pred_sync["risk_category"] == "HIGH"

    assert pred_zero["avg_daily_consumption"] == 6.0
    assert pred_zero["data_reliability"] == "INTERMITTENT"
    assert pred_zero["risk_category"] == "LOW"


def test_counterfactual_assumption_sensitivity_flag_disclosed(db_session: Session):
    """High unit-cost medicine where recommendation flips when unit-cost term is removed must be explicitly flagged."""
    now = datetime.now(timezone.utc)
    today = now.date()
    phc_east = db_session.execute(
        select(HealthcareFacility).where(HealthcareFacility.facility_code == "PHC-EAST-01")
    ).scalar_one()
    ins = db_session.execute(select(Medicine).where(Medicine.medicine_code == "MED-INS-01")).scalar_one()

    for d_off in range(1, 15):
        exists = db_session.execute(
            select(ConsumptionHistory).where(
                ConsumptionHistory.facility_id == phc_east.id,
                ConsumptionHistory.medicine_id == ins.id,
                ConsumptionHistory.usage_date == today - timedelta(days=d_off),
            )
        ).scalar_one_or_none()
        if exists is None:
            db_session.add(
                ConsumptionHistory(
                    facility_id=phc_east.id,
                    medicine_id=ins.id,
                    usage_date=today - timedelta(days=d_off),
                    quantity_consumed=4,
                )
            )
    db_session.commit()

    res = simulate_counterfactual_decisions(db_session, facility_id=phc_east.id, medicine_id=ins.id)
    assert res["recommended_strategy"] == "PROCURE"
    assert any(s.get("assumption_sensitive") is True for s in res["scenarios"])
    assert any("Assumption-sensitivity alert" in a for a in res["assumptions"])
    top = next(s for s in res["scenarios"] if s["strategy"] == res["recommended_strategy"])
    assert "Weight-sensitive" in top["ranking_rationale"]
    assert "not audited accounting profit" in top["ranking_rationale"]
