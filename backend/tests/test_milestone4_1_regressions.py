"""Milestone 4.1 Regression Tests: Part C Stockout Calibration & Counterfactual Decision Intelligence."""

from datetime import date, datetime, timedelta, timezone
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.facility import HealthcareFacility, Supplier
from app.models.inventory import ConsumptionHistory, InventoryRecord
from app.models.medicine import Medicine, MedicineBatch
from app.models.operations import ProcurementOrder
from app.services.counterfactual_service import simulate_counterfactual_decisions
from app.services.network_simulation_service import run_network_simulation
from app.services.redistribution_service import evaluate_redistribution_options
from app.services.stockout_service import predict_facility_medicine_stockout
from tests.conftest import login_and_get_headers


def _lookup(db: Session, fac_code: str, med_code: str) -> tuple[HealthcareFacility, Medicine]:
    fac = db.execute(select(HealthcareFacility).where(HealthcareFacility.facility_code == fac_code)).scalar_one()
    med = db.execute(select(Medicine).where(Medicine.medicine_code == med_code)).scalar_one()
    return fac, med


def test_missing_zero_days_and_intermittent_demand_do_not_trigger_false_alarm(db_session: Session):
    chc_west, sal = _lookup(db_session, "CHC-WEST-01", "MED-SAL-08")
    now = datetime.now(timezone.utc)
    today = now.date()

    # Give CHC-WEST-01 a valid batch with 150 confirmed units and burst consumption 24u every 5d
    # WITHOUT logging any zero-demand rows in between (6 event rows across 30 days -> true mean = 4.8/d)
    b_valid = db_session.execute(select(MedicineBatch).where(MedicineBatch.batch_number == "B-SAL-26A")).scalar_one()
    db_session.add(
        InventoryRecord(
            facility_id=chc_west.id,
            medicine_id=sal.id,
            batch_id=b_valid.id,
            quantity_on_hand=150,
            safety_stock_level=20,
            last_verified_at=now,
            verification_status="VERIFIED",
            is_transferable_confirmed=True,
        )
    )
    for d_off in (5, 10, 15, 20, 25, 30):
        db_session.add(
            ConsumptionHistory(
                facility_id=chc_west.id,
                medicine_id=sal.id,
                usage_date=today - timedelta(days=d_off),
                quantity_consumed=24,
            )
        )
    db_session.commit()

    pred = predict_facility_medicine_stockout(db_session, facility=chc_west, medicine=sal, reference_now=now)
    # Must NOT inflate burn to 24.0/day (would trigger false HIGH alert at 6.2d)!
    assert pred["avg_daily_consumption"] < 6.5
    assert pred["data_reliability"] == "INTERMITTENT"
    assert pred["risk_category"] in ("LOW", "MODERATE")


def test_recent_sudden_spike_and_unreliable_delayed_po_trigger_urgent_alerts(db_session: Session):
    phc_south, cef = _lookup(db_session, "PHC-SOUTH-01", "MED-CEF-07")
    now = datetime.now(timezone.utc)
    today = now.date()

    # 1. Pre-t0 recent demand spike (8/d for 24d, jumped to 28/d for last 6d) with 135 confirmed stock (~4.8d at 28/d)
    b_cef = db_session.execute(select(MedicineBatch).where(MedicineBatch.batch_number == "B-CEF-26A")).scalar_one()
    db_session.add(
        InventoryRecord(
            facility_id=phc_south.id,
            medicine_id=cef.id,
            batch_id=b_cef.id,
            quantity_on_hand=135,
            safety_stock_level=40,
            last_verified_at=now,
            verification_status="VERIFIED",
            is_transferable_confirmed=True,
        )
    )
    for d_off in range(1, 31):
        db_session.add(
            ConsumptionHistory(
                facility_id=phc_south.id,
                medicine_id=cef.id,
                usage_date=today - timedelta(days=d_off),
                quantity_consumed=28 if d_off <= 6 else 8,
            )
        )
    db_session.commit()

    pred_spike = predict_facility_medicine_stockout(db_session, facility=phc_south, medicine=cef, reference_now=now)
    assert pred_spike["avg_daily_consumption"] > 20.0
    assert pred_spike["uncertainty_level"] == "HIGH"
    assert pred_spike["risk_category"] in ("HIGH", "CRITICAL")

    # 2. Low-reliability supplier PO does NOT mask lead-time risk when local shelf stock < lead_time
    unrel_sup = Supplier(
        supplier_code="SUP-UNREL-99",
        name="Delayed Regional Supplier [SYNTHETIC]",
        average_lead_time_days=5,
        reliability_score=0.72,
        supports_cold_chain=True,
        is_active=True,
    )
    db_session.add(unrel_sup)
    db_session.flush()
    rec = db_session.execute(
        select(InventoryRecord).where(InventoryRecord.facility_id == phc_south.id, InventoryRecord.medicine_id == cef.id)
    ).scalar_one()
    rec.quantity_on_hand = 85  # < 4 days at ~23/day without PO arrival
    db_session.add(
        ProcurementOrder(
            order_code="PO-UNREL-99",
            facility_id=phc_south.id,
            medicine_id=cef.id,
            supplier_id=unrel_sup.id,
            quantity_ordered=400,
            estimated_cost_inr=26000.0,
            expected_delivery_at=now + timedelta(days=3),
            status="ORDERED",
        )
    )
    db_session.commit()

    pred_po = predict_facility_medicine_stockout(db_session, facility=phc_south, medicine=cef, reference_now=now)
    assert pred_po["supplier_reliability_score"] == 0.72
    assert pred_po["risk_category"] in ("HIGH", "CRITICAL")


def test_insufficient_history_exposes_uncertainty_instead_of_false_low_confidence(db_session: Session):
    chc_west, amx = _lookup(db_session, "CHC-WEST-01", "MED-AMX-03")
    now = datetime.now(timezone.utc)
    b_amx = db_session.execute(select(MedicineBatch).where(MedicineBatch.batch_number == "B-AMX-26A")).scalar_one()

    # Non-zero stock (90u) with 0 consumption history days -> must be INSUFFICIENT_DATA, NEVER LOW!
    db_session.add(
        InventoryRecord(
            facility_id=chc_west.id,
            medicine_id=amx.id,
            batch_id=b_amx.id,
            quantity_on_hand=90,
            safety_stock_level=40,
            last_verified_at=now,
            verification_status="VERIFIED",
            is_transferable_confirmed=True,
        )
    )
    db_session.commit()

    pred = predict_facility_medicine_stockout(db_session, facility=chc_west, medicine=amx, reference_now=now)
    assert pred["risk_category"] == "INSUFFICIENT_DATA"
    assert pred["data_reliability"] == "INSUFFICIENT"
    assert pred["uncertainty_level"] == "HIGH"


def test_counterfactual_expensive_transfer_vs_high_criticality_and_impossible_gates(db_session: Session):
    phc_east, pcm = _lookup(db_session, "PHC-EAST-01", "MED-PCM-05")
    _, ins = _lookup(db_session, "PHC-EAST-01", "MED-INS-01")
    _, cef = _lookup(db_session, "PHC-EAST-01", "MED-CEF-07")

    # 1. Expensive INR 466+ transfer to avoid INR 60 of standard Paracetamol (30u) must NOT outrank DO_NOTHING
    cf_pcm = simulate_counterfactual_decisions(db_session, facility_id=phc_east.id, medicine_id=pcm.id, target_quantity=30)
    assert cf_pcm["recommended_strategy"] == "DO_NOTHING"
    pcm_red = next(s for s in cf_pcm["scenarios"] if s["strategy"] == "REDISTRIBUTE")
    assert pcm_red["net_benefit_reference_inr"] < 0.0
    assert "falls below" in pcm_red["ranking_rationale"]

    # 2. High-criticality medicine (Ceftriaxone 30u shortage, Critical Care x3.0 multiplier) justifies expensive transfer!
    cf_cef = simulate_counterfactual_decisions(db_session, facility_id=phc_east.id, medicine_id=cef.id, target_quantity=30)
    assert cf_cef["recommended_strategy"] == "REDISTRIBUTE"
    cef_red = next(s for s in cf_cef["scenarios"] if s["strategy"] == "REDISTRIBUTE")
    assert cef_red["net_benefit_reference_inr"] > 0.0

    # 3. Impossible cold-chain intervention stays eliminated in Stage 1
    cf_ins = simulate_counterfactual_decisions(db_session, facility_id=phc_east.id, medicine_id=ins.id, target_quantity=20)
    ins_red = next(s for s in cf_ins["scenarios"] if s["strategy"] == "REDISTRIBUTE")
    assert ins_red["feasible"] is False
    assert ins_red["rank"] is None
    assert "Infeasible" in ins_red["ranking_rationale"]

    # 4. Ranking determinism & stability check
    cf_cef_repeat = simulate_counterfactual_decisions(db_session, facility_id=phc_east.id, medicine_id=cef.id, target_quantity=30)
    assert [s["strategy"] for s in sorted([x for x in cf_cef["scenarios"] if x["feasible"]], key=lambda k: k["rank"])] == [
        s["strategy"] for s in sorted([x for x in cf_cef_repeat["scenarios"] if x["feasible"]], key=lambda k: k["rank"])
    ]


def test_rbac_and_source_safety_protection_preserved_under_m41(client: TestClient, db_session: Session):
    east_hdrs = login_and_get_headers(client, "staff.phceast@medguard.demo")
    courier_hdrs = login_and_get_headers(client, "courier.arjun@medguard.demo")
    phc_east, amx = _lookup(db_session, "PHC-EAST-01", "MED-AMX-03")
    dh_north, _ = _lookup(db_session, "DH-NORTH-01", "MED-AMX-03")

    # Cross-facility counterfactual blocked for PHC-EAST against DH-NORTH
    assert (
        client.post(
            "/api/v1/intelligence/counterfactual-decisions",
            headers=east_hdrs,
            json={"facility_id": dh_north.id, "medicine_id": amx.id},
        ).status_code
        == 403
    )
    # Couriers still blocked from stockout predictions & counterfactuals
    assert client.get("/api/v1/intelligence/stockout-predictions", headers=courier_hdrs).status_code == 403

    # Source safety stock & inventory conservation still enforced
    plan = evaluate_redistribution_options(db_session, receiving_facility_id=phc_east.id, medicine_id=amx.id)
    for src in plan["recommended_sources"]:
        assert src["source_remaining_after_transfer"] >= src["source_protected_reserve"]

    sim = run_network_simulation(db_session, name="M41 Conservation Audit", scenario_type="DEMAND_SPIKE", demand_multiplier=3.0)
    alloc = sum(iv["quantity"] for iv in sim["proposed_interventions"])
    assert (
        sim["simulated_no_intervention_summary"]["total_projected_shortage_units"]
        - sim["simulated_with_intervention_summary"]["total_projected_shortage_units"]
    ) <= alloc
