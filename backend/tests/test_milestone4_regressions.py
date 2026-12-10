"""Milestone 4 Regression Tests: Invariants, Multi-Anomaly Truth Engine, Accounting, Security & Migrations."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import build_engine, get_db
from app.main import create_app
from app.models import Base
from app.models.facility import HealthcareFacility
from app.models.inventory import (
    ConsumptionHistory,
    InventoryRecord,
    InventoryValidationIssue,
)
from app.models.medicine import Medicine, MedicineBatch
from app.models.operations import TransferRequest
from app.services.counterfactual_service import simulate_counterfactual_decisions
from app.services.network_simulation_service import run_network_simulation
from app.services.redistribution_service import evaluate_redistribution_options
from app.services.seed_service import DEFAULT_DEMO_PASSWORD, seed_synthetic_network
from app.services.truth_engine import (
    IssueType,
    VerificationStatus,
    get_confirmed_transferable_stock,
    resolve_validation_issue,
    run_truth_engine_scan,
)
from tests.conftest import login_and_get_headers


def _lookup(db: Session, fac_code: str, med_code: str) -> tuple[HealthcareFacility, Medicine]:
    fac = db.execute(select(HealthcareFacility).where(HealthcareFacility.facility_code == fac_code)).scalar_one()
    med = db.execute(select(Medicine).where(Medicine.medicine_code == med_code)).scalar_one()
    return fac, med


def test_redistribution_blocks_unneeded_recipient_when_auto_planned(db_session: Session):
    dh_north, amx = _lookup(db_session, "DH-NORTH-01", "MED-AMX-03")
    plan = evaluate_redistribution_options(
        db_session, receiving_facility_id=dh_north.id, medicine_id=amx.id, requested_quantity=None
    )
    assert plan["receiving_risk_category"] == "LOW"
    assert plan["target_quantity"] == 0
    assert plan["transfer_feasible"] is False
    assert plan["recommended_sources"] == []
    assert "no projected shortage" in (plan["blocking_reason"] or "").lower()


def test_competing_and_concurrent_transfers_cannot_breach_protected_reserve(tmp_path: Path):
    db_file = tmp_path / "concurrent_reserve.db"
    engine = build_engine(f"sqlite:///{db_file.as_posix()}?timeout=30")
    Base.metadata.create_all(bind=engine)
    SessionMaker = sessionmaker(autocommit=False, autoflush=False, bind=engine, class_=Session)

    with SessionMaker() as seed_db:
        seed_synthetic_network(seed_db)
        # PHC-SOUTH-01 Amoxicillin has 240 confirmed; safety 50 + 10/d * 4d = 90 protected => 150 safe surplus
        phc_south, amx = _lookup(seed_db, "PHC-SOUTH-01", "MED-AMX-03")
        phc_east, _ = _lookup(seed_db, "PHC-EAST-01", "MED-AMX-03")
        chc_west, _ = _lookup(seed_db, "CHC-WEST-01", "MED-AMX-03")
        # Give CHC-WEST-01 an urgent Amoxicillin demand + zero stock so both clinics need stock
        today = date.today()
        for off in range(1, 15):
            seed_db.add(
                ConsumptionHistory(
                    facility_id=chc_west.id,
                    medicine_id=amx.id,
                    usage_date=today - timedelta(days=off),
                    quantity_consumed=12,
                )
            )
        seed_db.commit()
        south_id, east_id, west_id, med_id = phc_south.id, phc_east.id, chc_west.id, amx.id

    app = create_app()

    def _override_db():
        s = SessionMaker()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as client:
        admin_hdrs = login_and_get_headers(client, "admin@medguard.demo", DEFAULT_DEMO_PASSWORD)

        # Create TR1 for PHC-EAST-01 (100 of 150 surplus from PHC-SOUTH-01)
        tr1 = client.post(
            "/api/v1/transfers",
            headers=admin_hdrs,
            json={
                "source_facility_id": south_id,
                "destination_facility_id": east_id,
                "medicine_id": med_id,
                "quantity_requested": 100,
                "urgency": "CRITICAL",
            },
        )
        assert tr1.status_code == 201, tr1.text

        # Competing plan for CHC-WEST-01 MUST see only remaining 50 units (not double-allocate 150!)
        plan_west = evaluate_redistribution_options(
            SessionMaker(), receiving_facility_id=west_id, medicine_id=med_id, requested_quantity=100
        )
        south_opt = next((s for s in plan_west["recommended_sources"] if s["source_facility_id"] == south_id), None)
        assert south_opt is not None
        assert south_opt["recommended_quantity"] <= 50

        # Force-create a second PENDING_APPROVAL request for 100 units directly (simulating TOCTOU race)
        with SessionMaker() as s:
            existing_tr1 = s.execute(select(TransferRequest).where(TransferRequest.id == tr1.json()["id"])).scalar_one()
            tr2 = TransferRequest(
                request_code="TR-RACE-002",
                source_facility_id=south_id,
                destination_facility_id=west_id,
                medicine_id=med_id,
                batch_id=existing_tr1.batch_id,
                quantity_requested=100,
                urgency="CRITICAL",
                status="PENDING_APPROVAL",
            )
            s.add(tr2)
            s.commit()
            tr2_id = tr2.id

        # Concurrent approvals: only ONE may succeed (200); second MUST fail with 409 because 100+100 > 150 surplus
        def _approve(tid: int) -> int:
            with TestClient(app) as tc:
                return tc.post(
                    f"/api/v1/transfers/{tid}/review",
                    headers=admin_hdrs,
                    json={"decision": "APPROVED", "decision_notes": "Concurrency audit"},
                ).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_approve, tr1.json()["id"])
            f2 = pool.submit(_approve, tr2_id)
            codes = sorted([f1.result(), f2.result()])
        assert codes == [200, 409]

        with SessionMaker() as check_db:
            summary = get_confirmed_transferable_stock(check_db, south_id, med_id)
            # Remaining confirmed unreserved stock must NEVER drop below safety stock (50) + lead demand (40) = 90
            assert summary["confirmed_transferable_quantity"] >= 90

    app.dependency_overrides.clear()
    engine.dispose()


def test_truth_engine_no_phantom_record_and_multi_anomaly_combinations(client: TestClient, db_session: Session):
    admin_hdrs = login_and_get_headers(client, "admin@medguard.demo")
    phc_east, met = _lookup(db_session, "PHC-EAST-01", "MED-MET-06")
    batch_met = db_session.execute(select(MedicineBatch).where(MedicineBatch.batch_number == "B-MET-26A")).scalar_one()

    # PHC-EAST-01 has NO InventoryRecord for Metformin initially
    before_count = db_session.query(InventoryRecord).filter(
        InventoryRecord.facility_id == phc_east.id, InventoryRecord.medicine_id == met.id
    ).count()
    assert before_count == 0

    neg_resp = client.post(
        "/api/v1/inventory/transactions",
        headers=admin_hdrs,
        json={
            "transaction_ref": "TX-NO-PHANTOM-NEG",
            "facility_id": phc_east.id,
            "medicine_id": met.id,
            "batch_id": batch_met.id,
            "transaction_type": "CONSUMPTION",
            "quantity_delta": -15,
            "has_supporting_document": True,
        },
    )
    assert neg_resp.status_code == 422
    after_count = db_session.query(InventoryRecord).filter(
        InventoryRecord.facility_id == phc_east.id, InventoryRecord.medicine_id == met.id
    ).count()
    assert after_count == 0

    # Multi-anomaly combination: batch with expiry <= mfg AND stale verification (>= 30d)
    bad_combo_batch = MedicineBatch(
        medicine_id=met.id,
        batch_number="B-MET-COMBO-BAD",
        manufacturing_date=date(2026, 8, 1),
        expiry_date=date(2026, 7, 1),
        is_valid=True,
    )
    db_session.add(bad_combo_batch)
    db_session.flush()
    combo_rec = InventoryRecord(
        facility_id=phc_east.id,
        medicine_id=met.id,
        batch_id=bad_combo_batch.id,
        quantity_on_hand=200,
        safety_stock_level=20,
        last_verified_at=datetime.now(timezone.utc) - timedelta(days=45),
        verification_status=VerificationStatus.VERIFIED,
        is_transferable_confirmed=True,
    )
    db_session.add(combo_rec)
    db_session.commit()

    run_truth_engine_scan(db_session, facility_id=phc_east.id)
    issues = db_session.execute(
        select(InventoryValidationIssue).where(
            InventoryValidationIssue.inventory_record_id == combo_rec.id,
            InventoryValidationIssue.status == "OPEN",
        )
    ).scalars().all()
    issue_types = {iss.issue_type for iss in issues}
    assert {IssueType.EXPIRY_CONTRADICTION, IssueType.STALE_INVENTORY}.issubset(issue_types)
    for iss in issues:
        assert len(iss.explanation) > 10
        assert len(iss.recommended_action) > 10
        assert iss.blocks_transfer is True

    # Resolving ONLY STALE_INVENTORY must NOT make combo_rec transferable while EXPIRY_CONTRADICTION remains open!
    stale_issue = next(i for i in issues if i.issue_type == IssueType.STALE_INVENTORY)
    admin_user_id = 1
    resolve_validation_issue(
        db_session,
        issue=stale_issue,
        resolution_status="RESOLVED",
        resolution_note="Counted physically",
        corrected_quantity=200,
        actor_user_id=admin_user_id,
        actor_role="ADMIN",
    )
    db_session.refresh(combo_rec)
    assert combo_rec.verification_status == VerificationStatus.INVALID
    assert combo_rec.is_transferable_confirmed is False
    assert get_confirmed_transferable_stock(db_session, phc_east.id, met.id)["confirmed_transferable_quantity"] == 0


def test_counterfactual_do_nothing_wins_when_no_shortage_and_partial_digital_twin_conservation(db_session: Session):
    # 1. Well-stocked facility: DO_NOTHING already has 0.0 shortage days -> must recommend DO_NOTHING
    dh_north, amx = _lookup(db_session, "DH-NORTH-01", "MED-AMX-03")
    cf = simulate_counterfactual_decisions(db_session, facility_id=dh_north.id, medicine_id=amx.id)
    assert cf["recommended_strategy"] == "DO_NOTHING"
    s1 = next(s for s in cf["scenarios"] if s["strategy"] == "DO_NOTHING")
    assert s1["expected_shortage_days"] == 0.0

    # 2. Digital Twin partial mitigation shortage conservation + determinism
    sim_a = run_network_simulation(
        db_session,
        name="Audit Reproducibility Check A",
        scenario_type="DEMAND_SPIKE",
        demand_multiplier=3.5,
        apply_interventions=True,
    )
    sim_b = run_network_simulation(
        db_session,
        name="Audit Reproducibility Check B",
        scenario_type="DEMAND_SPIKE",
        demand_multiplier=3.5,
        apply_interventions=True,
    )
    assert sim_a["baseline_summary"] == sim_b["baseline_summary"]
    assert sim_a["simulated_no_intervention_summary"] == sim_b["simulated_no_intervention_summary"]
    assert sim_a["simulated_with_intervention_summary"] == sim_b["simulated_with_intervention_summary"]

    total_allocated = sum(iv["quantity"] for iv in sim_a["proposed_interventions"])
    shortage_before = sim_a["simulated_no_intervention_summary"]["total_projected_shortage_units"]
    shortage_after = sim_a["simulated_with_intervention_summary"]["total_projected_shortage_units"]
    assert shortage_after <= shortage_before
    # Reduced shortage units cannot exceed total units moved across facilities
    assert (shortage_before - shortage_after) <= total_allocated


def test_rbac_unauthorized_approval_cross_facility_request_and_no_secret_leakage(client: TestClient, db_session: Session):
    admin_hdrs = login_and_get_headers(client, "admin@medguard.demo")
    east_hdrs = login_and_get_headers(client, "staff.phceast@medguard.demo")
    south_hdrs = login_and_get_headers(client, "staff.phcsouth@medguard.demo")
    courier_hdrs = login_and_get_headers(client, "courier.arjun@medguard.demo")

    dh_north, amx = _lookup(db_session, "DH-NORTH-01", "MED-AMX-03")
    phc_east, _ = _lookup(db_session, "PHC-EAST-01", "MED-AMX-03")

    # Cross-facility transfer creation blocked (PHC-SOUTH staff creating request for PHC-EAST) -> 403
    cross_create = client.post(
        "/api/v1/transfers",
        headers=south_hdrs,
        json={
            "source_facility_id": dh_north.id,
            "destination_facility_id": phc_east.id,
            "medicine_id": amx.id,
            "quantity_requested": 60,
            "urgency": "HIGH",
        },
    )
    assert cross_create.status_code == 403

    # Valid transfer created by PHC-EAST
    ok_create = client.post(
        "/api/v1/transfers",
        headers=east_hdrs,
        json={
            "source_facility_id": dh_north.id,
            "destination_facility_id": phc_east.id,
            "medicine_id": amx.id,
            "quantity_requested": 60,
            "urgency": "CRITICAL",
        },
    )
    assert ok_create.status_code == 201
    tr_id = ok_create.json()["id"]

    # Facility staff & Courier CANNOT approve transfers -> 403
    for non_admin in (east_hdrs, south_hdrs, courier_hdrs):
        r = client.post(
            f"/api/v1/transfers/{tr_id}/review",
            headers=non_admin,
            json={"decision": "APPROVED", "decision_notes": "Self approval attempt"},
        )
        assert r.status_code == 403

    # Sensitive field non-exposure across API JSON responses
    for ep, hdrs in [
        ("/api/v1/auth/me", east_hdrs),
        ("/api/v1/audit-logs", admin_hdrs),
        ("/api/v1/deliveries/offers", courier_hdrs),
        ("/api/v1/transfers", admin_hdrs),
    ]:
        resp = client.get(ep, headers=hdrs)
        assert resp.status_code == 200
        body_text = resp.text.lower()
        for forbidden in ("password_hash", "otp_digest", "otp_salt", "otp_ciphertext", "argon2id"):
            assert forbidden not in body_text


def test_alembic_upgrade_and_downgrade_cycle_on_sqlite(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "alembic_cycle.db"
    monkeypatch.setenv("MEDGUARD_DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        alembic_cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
        alembic_cfg.set_main_option("script_location", str(Path(__file__).resolve().parent.parent / "alembic"))
        command.upgrade(alembic_cfg, "head")

        eng = create_engine(f"sqlite:///{db_file.as_posix()}")
        tables_up = set(inspect(eng).get_table_names())
        assert {
            "healthcare_facilities",
            "inventory_records",
            "transfer_requests",
            "delivery_jobs",
            "simulation_scenarios",
        }.issubset(tables_up)
        eng.dispose()

        command.downgrade(alembic_cfg, "base")
        eng2 = create_engine(f"sqlite:///{db_file.as_posix()}")
        tables_down = set(inspect(eng2).get_table_names()) - {"alembic_version"}
        assert tables_down == set()
        eng2.dispose()

        command.upgrade(alembic_cfg, "head")
    finally:
        get_settings.cache_clear()
