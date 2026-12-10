"""Phase 7 Tests: Stockout Prediction, Expiry/FEFO, Smart Redistribution, Counterfactuals, and Network Simulation."""

from datetime import date, datetime, timedelta, timezone
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.facility import HealthcareFacility, Supplier
from app.models.inventory import ConsumptionHistory, InventoryRecord
from app.models.medicine import Medicine, MedicineBatch
from app.models.operations import ProcurementOrder
from app.services.expiry_service import analyze_expiry_and_fefo
from app.services.stockout_service import predict_facility_medicine_stockout
from tests.conftest import login_and_get_headers


def _lookup(db: Session, fac_code: str, med_code: str) -> tuple[HealthcareFacility, Medicine]:
    fac = db.execute(select(HealthcareFacility).where(HealthcareFacility.facility_code == fac_code)).scalar_one()
    med = db.execute(select(Medicine).where(Medicine.medicine_code == med_code)).scalar_one()
    return fac, med


def test_stockout_prediction_cases_zero_high_incoming_lead_time_and_variability(db_session: Session):
    phc_east, amx = _lookup(db_session, "PHC-EAST-01", "MED-AMX-03")
    dh_north, ins = _lookup(db_session, "DH-NORTH-01", "MED-INS-01")
    chc_west, sal = _lookup(db_session, "CHC-WEST-01", "MED-SAL-08")

    # 1. High consumption / critical low stock (PHC-EAST-01 Amoxicillin: 36 units, ~18/day -> ~2.0 days)
    pred_high = predict_facility_medicine_stockout(db_session, facility=phc_east, medicine=amx)
    assert pred_high["risk_category"] == "CRITICAL"
    assert pred_high["estimated_days_until_stockout"] is not None
    assert pred_high["estimated_days_until_stockout"] <= 3.0
    assert pred_high["expected_shortage_quantity"] > 0
    assert len(pred_high["assumptions"]) >= 2
    assert len(pred_high["limitations"]) >= 2
    assert len(pred_high["contributing_factors"]) >= 1

    # 2. Delayed replenishment increases reorder point & expected shortage
    pred_delayed = predict_facility_medicine_stockout(
        db_session, facility=phc_east, medicine=amx, lead_time_override_days=12
    )
    assert pred_delayed["reorder_point"] > pred_high["reorder_point"]
    assert pred_delayed["expected_shortage_quantity"] > pred_high["expected_shortage_quantity"]

    # 3. Incoming stock extends days_until_stockout
    sup = db_session.execute(select(Supplier).where(Supplier.supplier_code == "SUP-APEX-01")).scalar_one()
    db_session.add(
        ProcurementOrder(
            order_code="PO-TEST-001",
            facility_id=phc_east.id,
            medicine_id=amx.id,
            supplier_id=sup.id,
            quantity_ordered=300,
            estimated_cost_inr=1950.0,
            expected_delivery_at=datetime.now(timezone.utc) + timedelta(days=1),
            status="ORDERED",
        )
    )
    db_session.commit()
    pred_incoming = predict_facility_medicine_stockout(db_session, facility=phc_east, medicine=amx)
    assert pred_incoming["incoming_stock_quantity"] == 300
    assert pred_incoming["estimated_days_until_stockout"] > pred_incoming["days_until_stockout_without_incoming"]

    # 4. Zero confirmed stock (CHC-WEST-01 Salbutamol only has invalid batch -> 0 confirmed)
    # Add 5 days of consumption so demand > 0
    today = date.today()
    for d in range(1, 6):
        db_session.add(
            ConsumptionHistory(
                facility_id=chc_west.id,
                medicine_id=sal.id,
                usage_date=today - timedelta(days=d),
                quantity_consumed=4,
            )
        )
    db_session.commit()
    pred_zero = predict_facility_medicine_stockout(db_session, facility=chc_west, medicine=sal)
    assert pred_zero["confirmed_available_quantity"] == 0
    assert pred_zero["excluded_unverified_quantity"] == 140
    assert pred_zero["risk_category"] == "CRITICAL"
    assert pred_zero["estimated_days_until_stockout"] == 0.0

    # 5. High demand variability increases demand_std_dev and dynamic safety stock
    # Inject spiky consumption at DH-NORTH-01 Insulin
    db_session.query(ConsumptionHistory).filter(
        ConsumptionHistory.facility_id == dh_north.id,
        ConsumptionHistory.medicine_id == ins.id,
    ).delete()
    for d in range(1, 11):
        db_session.add(
            ConsumptionHistory(
                facility_id=dh_north.id,
                medicine_id=ins.id,
                usage_date=today - timedelta(days=d),
                quantity_consumed=30 if d % 2 == 0 else 2,
            )
        )
    db_session.commit()
    pred_var = predict_facility_medicine_stockout(db_session, facility=dh_north, medicine=ins)
    assert pred_var["demand_std_dev"] > 10.0
    assert pred_var["demand_cv"] > 0.5
    assert pred_var["effective_safety_stock"] > pred_var["configured_safety_stock"]


def test_expiry_and_fefo_intelligence(db_session: Session):
    dh_north, amx = _lookup(db_session, "DH-NORTH-01", "MED-AMX-03")
    hub, oxy = _lookup(db_session, "HUB-CENTRAL-01", "MED-OXY-02")
    chc_west, ors = _lookup(db_session, "CHC-WEST-01", "MED-ORS-04")
    today = date.today()

    # DH-NORTH-01 has B-AMX-26B (exp ~28d) and B-AMX-26A (exp ~300d): FEFO rank 1 must be B-AMX-26B
    reports = analyze_expiry_and_fefo(db_session, facility_id=dh_north.id, medicine_id=amx.id)
    assert len(reports) == 2
    by_batch = {r["batch_number"]: r for r in reports}
    assert by_batch["B-AMX-26B"]["fefo_priority_rank"] == 1
    assert by_batch["B-AMX-26A"]["fefo_priority_rank"] == 2
    assert by_batch["B-AMX-26B"]["projected_unused_units_at_expiry"] == 0

    # HUB-CENTRAL-01 has B-OXY-26A (450 units, exp ~38d, 0 local consumption) -> HIGH risk & FEFO transfer feasible
    hub_oxy_reports = analyze_expiry_and_fefo(db_session, facility_id=hub.id, medicine_id=oxy.id)
    assert len(hub_oxy_reports) == 1
    assert hub_oxy_reports[0]["expiry_risk_level"] in ("CRITICAL", "HIGH")
    assert hub_oxy_reports[0]["projected_unused_units_at_expiry"] == 450
    assert hub_oxy_reports[0]["transfer_feasible"] is True

    # Add an already-expired batch + a 3-day near-expiry large batch that no facility can consume in time
    expired_batch = MedicineBatch(
        medicine_id=ors.id,
        batch_number="B-ORS-EXPIRED-TEST",
        manufacturing_date=today - timedelta(days=400),
        expiry_date=today - timedelta(days=2),
        is_valid=True,
    )
    short_batch = MedicineBatch(
        medicine_id=ors.id,
        batch_number="B-ORS-3DAY-TEST",
        manufacturing_date=today - timedelta(days=360),
        expiry_date=today + timedelta(days=3),
        is_valid=True,
    )
    db_session.add_all([expired_batch, short_batch])
    db_session.flush()
    db_session.add_all(
        [
            InventoryRecord(
                facility_id=chc_west.id,
                medicine_id=ors.id,
                batch_id=expired_batch.id,
                quantity_on_hand=75,
                safety_stock_level=10,
                last_verified_at=datetime.now(timezone.utc),
                verification_status="VERIFIED",
                is_transferable_confirmed=True,
            ),
            InventoryRecord(
                facility_id=chc_west.id,
                medicine_id=ors.id,
                batch_id=short_batch.id,
                quantity_on_hand=500,
                safety_stock_level=10,
                last_verified_at=datetime.now(timezone.utc),
                verification_status="VERIFIED",
                is_transferable_confirmed=True,
            ),
        ]
    )
    db_session.commit()

    ors_reports = analyze_expiry_and_fefo(db_session, facility_id=chc_west.id, medicine_id=ors.id)
    ors_by_batch = {r["batch_number"]: r for r in ors_reports}
    assert ors_by_batch["B-ORS-EXPIRED-TEST"]["expiry_risk_level"] == "EXPIRED"
    assert ors_by_batch["B-ORS-EXPIRED-TEST"]["transfer_feasible"] is False
    assert ors_by_batch["B-ORS-3DAY-TEST"]["projected_unused_units_at_expiry"] > 0
    assert ors_by_batch["B-ORS-3DAY-TEST"]["transfer_feasible"] is False


def test_smart_redistribution_rules_safety_stock_unverified_and_cold_chain(client: TestClient, db_session: Session):
    admin_headers = login_and_get_headers(client, "admin@medguard.demo")
    phc_east, amx = _lookup(db_session, "PHC-EAST-01", "MED-AMX-03")
    _, met = _lookup(db_session, "PHC-EAST-01", "MED-MET-06")
    _, ins = _lookup(db_session, "PHC-EAST-01", "MED-INS-01")
    phc_south, _ = _lookup(db_session, "PHC-SOUTH-01", "MED-MET-06")

    # 1. Amoxicillin to PHC-EAST-01: DH-NORTH-01 & HUB-CENTRAL-01 have verified surplus;
    #    PHC-SOUTH-01 has 240 units (safety 50 + 10/day * 4d = 90 -> surplus 150)
    resp = client.get(
        f"/api/v1/intelligence/redistribution-options?receiving_facility_id={phc_east.id}&medicine_id={amx.id}",
        headers=admin_headers,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["transfer_feasible"] is True
    assert len(data["recommended_sources"]) >= 2
    for src in data["recommended_sources"]:
        assert src["source_remaining_after_transfer"] >= src["source_protected_reserve"]

    # 2. Metformin to PHC-EAST-01: PHC-SOUTH-01 has 480 units BUT it is STALE -> MUST be rejected!
    met_resp = client.get(
        f"/api/v1/intelligence/redistribution-options?receiving_facility_id={phc_east.id}&medicine_id={met.id}&requested_quantity=100",
        headers=admin_headers,
    )
    assert met_resp.status_code == 200
    met_data = met_resp.json()
    rejected_ids = {r["source_facility_id"]: r for r in met_data["rejected_sources"]}
    assert phc_south.id in rejected_ids
    assert "STALE" in rejected_ids[phc_south.id]["rejection_reason"]

    # 3. Cold-chain restriction: PHC-EAST-01 lacks cold-chain storage -> Insulin transfer blocked!
    cold_resp = client.get(
        f"/api/v1/intelligence/redistribution-options?receiving_facility_id={phc_east.id}&medicine_id={ins.id}&requested_quantity=20",
        headers=admin_headers,
    )
    assert cold_resp.status_code == 200
    cold_data = cold_resp.json()
    assert cold_data["transfer_feasible"] is False
    assert "COLD_CHAIN" in cold_data["blocking_reason"]


def test_counterfactual_decision_simulator_all_four_strategies(client: TestClient, db_session: Session):
    east_headers = login_and_get_headers(client, "staff.phceast@medguard.demo")
    phc_east, amx = _lookup(db_session, "PHC-EAST-01", "MED-AMX-03")

    resp = client.post(
        "/api/v1/intelligence/counterfactual-decisions",
        headers=east_headers,
        json={"facility_id": phc_east.id, "medicine_id": amx.id},
    )
    assert resp.status_code == 200
    body = resp.json()
    strategies = {s["strategy"]: s for s in body["scenarios"]}
    assert set(strategies.keys()) == {"DO_NOTHING", "REDISTRIBUTE", "PROCURE", "HYBRID"}
    assert strategies["DO_NOTHING"]["expected_shortage_days"] > strategies["REDISTRIBUTE"]["expected_shortage_days"]
    assert strategies["PROCURE"]["estimated_procurement_cost_inr"] > 0
    assert strategies["REDISTRIBUTE"]["estimated_procurement_cost_inr"] == 0.0
    assert "not guaranteed" in body["disclaimer"].lower()


def test_supply_network_digital_twin_scenarios_and_intervention_comparison(client: TestClient, db_session: Session):
    admin_headers = login_and_get_headers(client, "admin@medguard.demo")
    hub, amx = _lookup(db_session, "HUB-CENTRAL-01", "MED-AMX-03")
    phc_east, _ = _lookup(db_session, "PHC-EAST-01", "MED-AMX-03")
    phc_south, _ = _lookup(db_session, "PHC-SOUTH-01", "MED-AMX-03")

    # 1. Demand spike + supplier delay across multiple facilities
    sim_resp = client.post(
        "/api/v1/simulations/network",
        headers=admin_headers,
        json={
            "name": "Monsoon Demand Surge + Supplier Delay",
            "scenario_type": "MULTI_FACILITY_SHORTAGE",
            "demand_multiplier": 3.0,
            "supplier_delay_days": 7,
            "target_facility_ids": [phc_east.id, phc_south.id],
            "apply_interventions": True,
        },
    )
    assert sim_resp.status_code == 200
    sim = sim_resp.json()
    assert sim["affected_facilities_count"] >= 2
    assert sim["simulated_no_intervention_summary"]["critical_or_high_count"] >= sim["baseline_summary"]["critical_or_high_count"]
    assert len(sim["proposed_interventions"]) >= 1
    assert (
        sim["simulated_with_intervention_summary"]["critical_or_high_count"]
        <= sim["simulated_no_intervention_summary"]["critical_or_high_count"]
    )

    # 2. Central warehouse disruption (HUB-CENTRAL-01 offline)
    disrupt_resp = client.post(
        "/api/v1/simulations/network",
        headers=admin_headers,
        json={
            "name": "Central Hub Power & Dispatch Outage",
            "scenario_type": "WAREHOUSE_DISRUPTION",
            "disrupted_facility_id": hub.id,
            "supplier_delay_days": 5,
            "apply_interventions": True,
        },
    )
    assert disrupt_resp.status_code == 200
    disrupt = disrupt_resp.json()
    for iv in disrupt["proposed_interventions"]:
        # Disrupted hub must NEVER be recommended as a source!
        assert iv["source_facility_id"] != hub.id

    # Admin can retrieve saved simulations; Facility staff blocked (403)
    list_resp = client.get("/api/v1/simulations/network", headers=admin_headers)
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 2

    east_headers = login_and_get_headers(client, "staff.phceast@medguard.demo")
    assert client.get("/api/v1/simulations/network", headers=east_headers).status_code == 403


def test_redistribution_caps_near_expiry_batch_to_receiver_consumable_quantity(db_session: Session):
    from app.services.redistribution_service import evaluate_redistribution_options

    phc_east, amx = _lookup(db_session, "PHC-EAST-01", "MED-AMX-03")
    chc_west, _ = _lookup(db_session, "CHC-WEST-01", "MED-AMX-03")
    today = date.today()

    # Create a 10-day near-expiry batch of 400 units at CHC-WEST-01 (no local demand)
    short_batch = MedicineBatch(
        medicine_id=amx.id,
        batch_number="B-AMX-10DAY-AUDIT",
        manufacturing_date=today - timedelta(days=300),
        expiry_date=today + timedelta(days=10),
        is_valid=True,
    )
    db_session.add(short_batch)
    db_session.flush()
    db_session.add(
        InventoryRecord(
            facility_id=chc_west.id,
            medicine_id=amx.id,
            batch_id=short_batch.id,
            quantity_on_hand=400,
            safety_stock_level=20,
            last_verified_at=datetime.now(timezone.utc),
            verification_status="VERIFIED",
            is_transferable_confirmed=True,
        )
    )
    db_session.commit()

    plan = evaluate_redistribution_options(
        db_session, receiving_facility_id=phc_east.id, medicine_id=amx.id, requested_quantity=350
    )
    chc_opt = next(s for s in plan["recommended_sources"] if s["source_facility_id"] == chc_west.id)
    # PHC-EAST-01 consumes 18/day; over 9 usable days max safe consumable is int(18 * 9 * 0.9) = 145
    assert chc_opt["recommended_quantity"] <= int(18 * 9)
