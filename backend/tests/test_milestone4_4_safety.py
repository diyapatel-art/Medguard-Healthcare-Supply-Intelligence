"""Milestone 4.4 Procurement Uncertainty, Demand Reduction & Safety Correction Regression Tests."""

from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.facility import HealthcareFacility, Supplier
from app.models.inventory import ConsumptionHistory, InventoryRecord, InventoryTransaction
from app.models.medicine import Medicine, MedicineBatch
from app.models.operations import ProcurementOrder
from app.services.redistribution_service import evaluate_redistribution_options
from app.services.stockout_service import (
    build_stockout_batch_context,
    predict_facility_medicine_stockout,
)
from tests.conftest import login_and_get_headers


def _make_pair(db: Session, tag: str, *, rel: float = 0.95, lead: int = 4, stock: int = 80, rate: int = 20, ver_age: int = 1):
    now = datetime(2026, 8, 1, 10, 0, tzinfo=timezone.utc)
    today = now.date()
    sup = Supplier(
        supplier_code=f"SUP-44-{tag}",
        name=f"M44 Sup {tag}",
        average_lead_time_days=lead,
        reliability_score=rel,
        supports_cold_chain=True,
        is_active=True,
    )
    fac = HealthcareFacility(
        facility_code=f"FAC-44-{tag}",
        name=f"M44 Clinic {tag} [SYNTHETIC]",
        facility_type="PHC",
        district="M44",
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
        medicine_code=f"MED-44-{tag}",
        name=f"M44 Med {tag}",
        generic_name="Amoxicillin",
        category="Essential",
        dosage_form="Tablet",
        unit="tablets",
        storage_requirement="AMBIENT",
        unit_cost_inr=10.0,
        is_essential=True,
        min_shelf_life_days_for_transfer=30,
    )
    db.add_all([sup, fac, med])
    db.flush()

    batch = MedicineBatch(
        medicine_id=med.id,
        supplier_id=sup.id,
        batch_number=f"B-44-{tag}",
        manufacturing_date=today - timedelta(days=90),
        expiry_date=today + timedelta(days=200),
        is_valid=True,
    )
    db.add(batch)
    db.flush()

    inv = InventoryRecord(
        facility_id=fac.id,
        medicine_id=med.id,
        batch_id=batch.id,
        quantity_on_hand=stock,
        safety_stock_level=rate * 2,
        last_verified_at=now - timedelta(days=ver_age),
        verification_status="VERIFIED",
        is_transferable_confirmed=True,
    )
    db.add(inv)
    db.flush()

    for off in range(1, 31):
        db.add(
            ConsumptionHistory(
                facility_id=fac.id,
                medicine_id=med.id,
                usage_date=today - timedelta(days=off),
                quantity_consumed=rate,
            )
        )
    db.commit()
    return now, sup, fac, med, batch, inv


def test_unreceived_po_cancellation_partial_receipt_and_overdue_rules(db_session: Session):
    """Unreceived PO never inflates confirmed stock; CANCELLED, RECEIPT conflict, partial, and overdue POs behave safely."""
    now, sup, fac, med, batch, inv = _make_pair(db_session, "DISR", rel=0.97, lead=4, stock=80, rate=20)

    # 1. Unshipped ORDERED PO from high-reliability vendor (0.97): cannot inflate confirmed stock OR mask physical shortage
    po = ProcurementOrder(
        order_code="PO-44-OPEN",
        facility_id=fac.id,
        medicine_id=med.id,
        supplier_id=sup.id,
        quantity_ordered=200,
        estimated_cost_inr=2000.0,
        expected_delivery_at=now + timedelta(days=2),
        status="ORDERED",
    )
    db_session.add(po)
    db_session.commit()

    pred = predict_facility_medicine_stockout(db_session, facility=fac, medicine=med, reference_now=now)
    ctx = build_stockout_batch_context(db_session, reference_now=now)
    pred_batch = predict_facility_medicine_stockout(db_session, facility=fac, medicine=med, reference_now=now, context=ctx)
    assert pred == pred_batch
    assert pred["confirmed_available_quantity"] == 80  # NEVER 280
    assert pred["expected_incoming_quantity"] == 200
    assert pred["projected_stock_position"] == 280
    assert pred["confirmed_stock_runway_days"] == 4.0
    assert pred["projected_runway_days"] == 14.0
    assert pred["incoming_supply_status"] == "AT_RISK"
    assert pred["risk_category"] == "HIGH"  # High reliability 0.97 MUST NOT hide unshipped shelf exposure
    assert pred["uncertainty_level"] == "HIGH"
    assert len(pred["procurement_scenarios"]) == 4

    # 2. Low-reliability supplier marked IN_TRANSIT covering demand cleanly -> NOT blindly elevated without cause, uncertainty stays contextual
    po.status = "IN_TRANSIT"
    sup.reliability_score = 0.65
    db_session.commit()
    in_tr_pred = predict_facility_medicine_stockout(db_session, facility=fac, medicine=med, reference_now=now)
    assert in_tr_pred["uncertainty_level"] == "HIGH"
    assert in_tr_pred["risk_category"] == "MODERATE"
    assert in_tr_pred["incoming_supply_status"] == "AT_RISK"

    # 3. Receipt transaction already posted against PO-44-OPEN (status conflict) -> zero residual double-count
    po.status = "ORDERED"
    db_session.add(
        InventoryTransaction(
            transaction_ref="TX-REC-PO-44-OPEN",
            inventory_record_id=inv.id,
            facility_id=fac.id,
            medicine_id=med.id,
            batch_id=batch.id,
            transaction_type="RECEIPT",
            quantity_delta=200,
            previous_quantity=0,
            new_quantity=80,
            has_supporting_document=True,
            reference_note="Receipt against PO-44-OPEN",
        )
    )
    db_session.commit()
    conflict_pred = predict_facility_medicine_stockout(db_session, facility=fac, medicine=med, reference_now=now)
    assert conflict_pred["expected_incoming_quantity"] == 0
    assert conflict_pred["incoming_supply_status"] == "DISRUPTED"
    assert any("STATUS_CONFLICT_ALREADY_RECEIVED" in f for f in conflict_pred["contributing_factors"])

    # 4. Partial fulfillment PO (ordered 200, received 140 -> credits ONLY 60 remaining) + overdue PO excluded from guaranteed arrival
    po2 = ProcurementOrder(
        order_code="PO-44-PART",
        facility_id=fac.id,
        medicine_id=med.id,
        supplier_id=sup.id,
        quantity_ordered=200,
        estimated_cost_inr=2000.0,
        expected_delivery_at=now + timedelta(days=2),
        status="PARTIALLY_FULFILLED",
    )
    po3_overdue = ProcurementOrder(
        order_code="PO-44-OVERDUE",
        facility_id=fac.id,
        medicine_id=med.id,
        supplier_id=sup.id,
        quantity_ordered=150,
        estimated_cost_inr=1500.0,
        expected_delivery_at=now - timedelta(days=3),
        status="ORDERED",
    )
    db_session.add_all([po2, po3_overdue])
    db_session.add(
        InventoryTransaction(
            transaction_ref="TX-REC-PO-44-PART-1",
            inventory_record_id=inv.id,
            facility_id=fac.id,
            medicine_id=med.id,
            batch_id=batch.id,
            transaction_type="RECEIPT",
            quantity_delta=140,
            previous_quantity=0,
            new_quantity=80,
            has_supporting_document=True,
            reference_note="Partial receipt PO-44-PART",
        )
    )
    db_session.commit()
    partial_pred = predict_facility_medicine_stockout(db_session, facility=fac, medicine=med, reference_now=now)
    assert partial_pred["expected_incoming_quantity"] == 60
    assert partial_pred["incoming_supply_status"] == "DISRUPTED"

    # 5. Cancelled PO removes contribution cleanly
    po2.status = "CANCELLED"
    db_session.commit()
    canc_pred = predict_facility_medicine_stockout(db_session, facility=fac, medicine=med, reference_now=now)
    assert canc_pred["expected_incoming_quantity"] == 0
    assert canc_pred["projected_runway_days"] == canc_pred["confirmed_stock_runway_days"]


def test_demand_reduction_vs_temporary_dip_recovery_and_upward_surge(db_session: Session):
    """Sustained reduction avoids persistent FP overprediction; 3-day dip and post-drop upward surge stay responsive."""
    now, _sup, fac, med, _b, _inv = _make_pair(db_session, "DEMRED", stock=90, rate=32, ver_age=1)
    today = now.date()

    # Case A: Sustained drop 32/d -> 6/d across final 7 days (true runway 15.0d -> not urgent emergency)
    hist_rows = db_session.execute(
        select(ConsumptionHistory).where(ConsumptionHistory.facility_id == fac.id, ConsumptionHistory.medicine_id == med.id)
    ).scalars().all()
    for row in hist_rows:
        off = (today - row.usage_date).days
        row.quantity_consumed = 6 if off <= 7 else 32
    db_session.commit()
    pred_sust = predict_facility_medicine_stockout(db_session, facility=fac, medicine=med, reference_now=now)
    assert pred_sust["avg_daily_consumption"] < 14.0
    assert pred_sust["risk_category"] != "HIGH" and pred_sust["risk_category"] != "CRITICAL"
    assert pred_sust["uncertainty_level"] == "HIGH"

    # Case B: Temporary 3-day dip followed by full recovery (days 4..6 = 6, days 1..3 = 32 -> must NOT underpredict)
    for row in hist_rows:
        off = (today - row.usage_date).days
        row.quantity_consumed = 6 if off in (4, 5, 6) else 32
    db_session.commit()
    pred_dip = predict_facility_medicine_stockout(db_session, facility=fac, medicine=med, reference_now=now)
    assert pred_dip["avg_daily_consumption"] > 24.0
    assert pred_dip["risk_category"] in ("HIGH", "CRITICAL")

    # Case C: Rebound increase after reduction -> stays sensitive to upward increase
    for row in hist_rows:
        off = (today - row.usage_date).days
        if off <= 7:
            row.quantity_consumed = 48
        else:
            row.quantity_consumed = 14
    db_session.commit()
    pred_surge = predict_facility_medicine_stockout(db_session, facility=fac, medicine=med, reference_now=now)
    assert pred_surge["avg_daily_consumption"] > 35.0
    assert pred_surge["risk_category"] in ("CRITICAL", "HIGH")


def test_truth_engine_redistribution_reserve_and_api_exposure(client: TestClient, db_session: Session):
    """Donor reserve protection holds and API returns CONFIRMED/EXPECTED/AT_RISK schema cleanly."""
    phc_east = db_session.execute(
        select(HealthcareFacility).where(HealthcareFacility.facility_code == "PHC-EAST-01")
    ).scalar_one()
    amx = db_session.execute(select(Medicine).where(Medicine.medicine_code == "MED-AMX-03")).scalar_one()

    plan = evaluate_redistribution_options(db_session, receiving_facility_id=phc_east.id, medicine_id=amx.id)
    assert plan["transfer_feasible"] is True
    for src in plan["recommended_sources"]:
        assert src["source_remaining_after_transfer"] >= src["source_protected_reserve"]

    admin_headers = login_and_get_headers(client, "admin@medguard.demo")
    resp = client.get(f"/api/v1/intelligence/stockout-predictions?facility_id={phc_east.id}", headers=admin_headers)
    assert resp.status_code == 200
    items = resp.json()
    assert len(items) >= 1
    first = items[0]
    assert "confirmed_stock_runway_days" in first
    assert "projected_runway_days" in first
    assert "expected_incoming_quantity" in first
    assert "projected_stock_position" in first
    assert "incoming_supply_status" in first
    assert "incoming_order_disclosures" in first
    assert "procurement_scenarios" in first
