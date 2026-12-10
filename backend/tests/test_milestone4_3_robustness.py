"""Milestone 4.3 Robustness, Metamorphic Invariant, Ablation & Counterfactual Stress Tests."""

from datetime import date, datetime, timedelta, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.facility import HealthcareFacility, Supplier
from app.models.inventory import ConsumptionHistory, InventoryRecord
from app.models.medicine import Medicine, MedicineBatch
from app.models.operations import ProcurementOrder
from app.services.counterfactual_service import simulate_counterfactual_decisions
from app.services.stockout_service import predict_facility_medicine_stockout
from app.services.truth_engine import get_confirmed_transferable_stock


RISK_RANK = {"LOW": 0, "MODERATE": 1, "HIGH": 2, "CRITICAL": 3}


def test_metamorphic_stockout_and_staleness_monotonicity(db_session: Session):
    """MR1-MR5: Adding stock, increasing demand, delaying POs, staling stock, and dropping history obey invariants."""
    now = datetime.now(timezone.utc)
    phc_east = db_session.execute(
        select(HealthcareFacility).where(HealthcareFacility.facility_code == "PHC-EAST-01")
    ).scalar_one()
    amx = db_session.execute(select(Medicine).where(Medicine.medicine_code == "MED-AMX-03")).scalar_one()
    sup = db_session.execute(select(Supplier).order_by(Supplier.id)).scalars().first()
    assert sup is not None

    base = predict_facility_medicine_stockout(db_session, facility=phc_east, medicine=amx, reference_now=now)
    assert base["avg_daily_consumption"] > 0

    # MR1: Increasing confirmed stock cannot shorten runway or worsen risk
    rec = db_session.execute(
        select(InventoryRecord).where(
            InventoryRecord.facility_id == phc_east.id,
            InventoryRecord.medicine_id == amx.id,
            InventoryRecord.verification_status == "VERIFIED",
        )
    ).scalars().first()
    assert rec is not None
    orig_qty = rec.quantity_on_hand
    rec.quantity_on_hand = orig_qty + 120
    db_session.flush()
    up_stock = predict_facility_medicine_stockout(db_session, facility=phc_east, medicine=amx, reference_now=now)
    rec.quantity_on_hand = orig_qty
    db_session.flush()
    assert up_stock["estimated_days_until_stockout"] >= base["estimated_days_until_stockout"]
    assert RISK_RANK[up_stock["risk_category"]] <= RISK_RANK[base["risk_category"]]

    # MR2: Increasing demand multiplier cannot lengthen runway or reduce risk
    up_dem = predict_facility_medicine_stockout(
        db_session, facility=phc_east, medicine=amx, reference_now=now, demand_multiplier=1.6
    )
    assert up_dem["estimated_days_until_stockout"] <= base["estimated_days_until_stockout"]
    assert RISK_RANK[up_dem["risk_category"]] >= RISK_RANK[base["risk_category"]]

    # MR3: Delaying an incoming PO cannot improve forecast or reduce risk
    po = ProcurementOrder(
        order_code="PO-M43-MR3",
        facility_id=phc_east.id,
        medicine_id=amx.id,
        supplier_id=sup.id,
        quantity_ordered=200,
        estimated_cost_inr=1300.0,
        expected_delivery_at=now + timedelta(days=1),
        status="ORDERED",
    )
    db_session.add(po)
    db_session.flush()
    early_po = predict_facility_medicine_stockout(db_session, facility=phc_east, medicine=amx, reference_now=now)
    po.expected_delivery_at = now + timedelta(days=8)
    db_session.flush()
    delayed_po = predict_facility_medicine_stockout(db_session, facility=phc_east, medicine=amx, reference_now=now)
    assert delayed_po["estimated_days_until_stockout"] <= early_po["estimated_days_until_stockout"]
    assert RISK_RANK[delayed_po["risk_category"]] >= RISK_RANK[early_po["risk_category"]]

    # MR4: Marking record stale cannot increase confirmed transferable stock
    confirmed_before = get_confirmed_transferable_stock(db_session, phc_east.id, amx.id, reference_now=now)[
        "confirmed_transferable_quantity"
    ]
    orig_verified = rec.last_verified_at
    rec.last_verified_at = now - timedelta(days=35)
    db_session.flush()
    confirmed_stale = get_confirmed_transferable_stock(db_session, phc_east.id, amx.id, reference_now=now)[
        "confirmed_transferable_quantity"
    ]
    rec.last_verified_at = orig_verified
    db_session.flush()
    assert confirmed_stale <= confirmed_before and confirmed_stale == 0

    # MR5: Removing reliable history (<3d) must never lower uncertainty or predict LOW
    ch_rows = db_session.execute(
        select(ConsumptionHistory)
        .where(ConsumptionHistory.facility_id == phc_east.id, ConsumptionHistory.medicine_id == amx.id)
        .order_by(ConsumptionHistory.usage_date.desc())
    ).scalars().all()
    for r in ch_rows[2:]:
        db_session.delete(r)
    db_session.flush()
    stripped = predict_facility_medicine_stockout(db_session, facility=phc_east, medicine=amx, reference_now=now)
    assert stripped["risk_category"] in {"INSUFFICIENT_DATA", "CRITICAL"}
    assert stripped["uncertainty_level"] == "HIGH"


def test_metamorphic_counterfactual_cost_and_stage1_feasibility_invariance(db_session: Session):
    """MR6 & MR7: Higher transfer cost lowers REDISTRIBUTE net score; huge W_day never unlocks Stage-1 infeasible plans."""
    phc_east = db_session.execute(
        select(HealthcareFacility).where(HealthcareFacility.facility_code == "PHC-EAST-01")
    ).scalar_one()
    amx = db_session.execute(select(Medicine).where(Medicine.medicine_code == "MED-AMX-03")).scalar_one()
    dh_north = db_session.execute(
        select(HealthcareFacility).where(HealthcareFacility.facility_code == "DH-NORTH-01")
    ).scalar_one()

    base_cf = simulate_counterfactual_decisions(
        db_session, facility_id=phc_east.id, medicine_id=amx.id, transfer_cost_multiplier=1.0
    )
    expensive_cf = simulate_counterfactual_decisions(
        db_session, facility_id=phc_east.id, medicine_id=amx.id, transfer_cost_multiplier=4.0
    )
    r_base = next(s for s in base_cf["scenarios"] if s["strategy"] == "REDISTRIBUTE")
    r_exp = next(s for s in expensive_cf["scenarios"] if s["strategy"] == "REDISTRIBUTE")
    assert r_base["feasible"] and r_exp["feasible"]
    assert r_exp["estimated_total_cost_inr"] > r_base["estimated_total_cost_inr"]
    assert r_exp["net_benefit_reference_inr"] < r_base["net_benefit_reference_inr"]

    # MR7: Zero-need recipient (DH-NORTH-01) keeps REDISTRIBUTE & HYBRID Stage-1 infeasible even at W_day = 100,000
    healthy_normal = simulate_counterfactual_decisions(
        db_session, facility_id=dh_north.id, medicine_id=amx.id, shortage_day_weight_inr=180.0
    )
    healthy_huge_w = simulate_counterfactual_decisions(
        db_session, facility_id=dh_north.id, medicine_id=amx.id, shortage_day_weight_inr=100000.0
    )
    assert {s["strategy"]: s["feasible"] for s in healthy_normal["scenarios"]} == {
        s["strategy"]: s["feasible"] for s in healthy_huge_w["scenarios"]
    }
    assert healthy_huge_w["recommended_strategy"] == "DO_NOTHING"


def test_stress_conflicting_invalid_batch_and_high_rel_unexpected_delay(db_session: Session):
    """Conflicting invalid batches are excluded cleanly; high-reliability PO cancellation/delay exposes current limitation honestly."""
    now = datetime(2026, 7, 10, 10, 0, tzinfo=timezone.utc)
    today = now.date()

    sup = Supplier(
        supplier_code="SUP-M43-STR",
        name="Stress Conflicting Supplier",
        average_lead_time_days=4,
        reliability_score=0.97,
        supports_cold_chain=True,
        is_active=True,
    )
    fac = HealthcareFacility(
        facility_code="FAC-M43-STR",
        name="Stress Conflicting Clinic [SYNTHETIC]",
        facility_type="PHC",
        district="Stress",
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
        medicine_code="MED-M43-STR",
        name="Stress Tablet",
        generic_name="Amoxicillin",
        category="Essential",
        dosage_form="Tablet",
        unit="units",
        storage_requirement="AMBIENT",
        unit_cost_inr=10.0,
        is_essential=True,
        min_shelf_life_days_for_transfer=30,
    )
    db_session.add_all([sup, fac, med])
    db_session.flush()

    b_valid = MedicineBatch(
        medicine_id=med.id,
        supplier_id=sup.id,
        batch_number="B-M43-VAL",
        manufacturing_date=today - timedelta(days=90),
        expiry_date=today + timedelta(days=200),
        is_valid=True,
    )
    b_invalid = MedicineBatch(
        medicine_id=med.id,
        supplier_id=sup.id,
        batch_number="B-M43-INV",
        manufacturing_date=today - timedelta(days=10),
        expiry_date=today - timedelta(days=20),
        is_valid=False,
    )
    db_session.add_all([b_valid, b_invalid])
    db_session.flush()

    db_session.add_all(
        [
            InventoryRecord(
                facility_id=fac.id,
                medicine_id=med.id,
                batch_id=b_valid.id,
                quantity_on_hand=60,
                safety_stock_level=40,
                last_verified_at=now - timedelta(days=1),
                verification_status="VERIFIED",
                is_transferable_confirmed=True,
            ),
            InventoryRecord(
                facility_id=fac.id,
                medicine_id=med.id,
                batch_id=b_invalid.id,
                quantity_on_hand=500,
                quarantined_quantity=500,
                safety_stock_level=0,
                last_verified_at=now - timedelta(days=1),
                verification_status="INVALID",
                is_transferable_confirmed=False,
            ),
        ]
    )
    for off in range(1, 31):
        db_session.add(
            ConsumptionHistory(
                facility_id=fac.id,
                medicine_id=med.id,
                usage_date=today - timedelta(days=off),
                quantity_consumed=20,
            )
        )
    db_session.commit()

    pred = predict_facility_medicine_stockout(db_session, facility=fac, medicine=med, reference_now=now)
    assert pred["confirmed_available_quantity"] == 60
    assert pred["excluded_unverified_quantity"] == 500
    assert pred["estimated_days_until_stockout"] == 3.0
    assert pred["risk_category"] == "CRITICAL"

    # When reliability=0.97 has unannounced scheduled PO, verify deterministic exclude_incoming gives safe fallback view
    db_session.add(
        ProcurementOrder(
            order_code="PO-M43-STR",
            facility_id=fac.id,
            medicine_id=med.id,
            supplier_id=sup.id,
            quantity_ordered=200,
            estimated_cost_inr=2000.0,
            expected_delivery_at=now + timedelta(days=2),
            status="ORDERED",
        )
    )
    db_session.commit()
    with_po = predict_facility_medicine_stockout(db_session, facility=fac, medicine=med, reference_now=now)
    without_po = predict_facility_medicine_stockout(
        db_session, facility=fac, medicine=med, reference_now=now, exclude_incoming=True
    )
    assert with_po["days_until_stockout_without_incoming"] == 3.0
    assert without_po["risk_category"] == "CRITICAL"
