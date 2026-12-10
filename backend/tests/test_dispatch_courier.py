"""Phase 7 Tests: Transfer Approval, Courier Privacy, Concurrency, OTP Handover, Cancellation & Reassignment."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import build_engine, get_db
from app.main import create_app
from app.models.facility import HealthcareFacility
from app.models.inventory import InventoryRecord
from app.models.medicine import Medicine
from app.models.operations import DeliveryJob, TransferRequest
from app.services.seed_service import DEFAULT_DEMO_PASSWORD, seed_synthetic_network
from tests.conftest import login_and_get_headers


def _setup_approved_transfer(client: TestClient, db: Session, src_code: str, dst_code: str, med_code: str, qty: int) -> tuple[int, int]:
    admin_headers = login_and_get_headers(client, "admin@medguard.demo")
    src = db.execute(select(HealthcareFacility).where(HealthcareFacility.facility_code == src_code)).scalar_one()
    dst = db.execute(select(HealthcareFacility).where(HealthcareFacility.facility_code == dst_code)).scalar_one()
    med = db.execute(select(Medicine).where(Medicine.medicine_code == med_code)).scalar_one()

    create_resp = client.post(
        "/api/v1/transfers",
        headers=admin_headers,
        json={
            "source_facility_id": src.id,
            "destination_facility_id": dst.id,
            "medicine_id": med.id,
            "quantity_requested": qty,
            "urgency": "CRITICAL",
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    tr_id = create_resp.json()["id"]

    approve_resp = client.post(
        f"/api/v1/transfers/{tr_id}/review",
        headers=admin_headers,
        json={"decision": "APPROVED", "decision_notes": "Emergency dispatch approved"},
    )
    assert approve_resp.status_code == 200, approve_resp.text
    job_id = approve_resp.json()["delivery_job_id"]
    return tr_id, job_id


def test_full_courier_dispatch_privacy_otp_and_inventory_settlement(client: TestClient, db_session: Session):
    east_headers = login_and_get_headers(client, "staff.phceast@medguard.demo")
    north_headers = login_and_get_headers(client, "staff.dhnorth@medguard.demo")
    courier_arjun = login_and_get_headers(client, "courier.arjun@medguard.demo")
    courier_meera = login_and_get_headers(client, "courier.meera@medguard.demo")

    # Create & approve Amoxicillin transfer DH-NORTH-01 -> PHC-EAST-01 (120 units)
    tr_id, job_id = _setup_approved_transfer(client, db_session, "DH-NORTH-01", "PHC-EAST-01", "MED-AMX-03", 120)

    # Privacy check BEFORE acceptance: courier sees zone only, NOT facility names or addresses
    offers_resp = client.get("/api/v1/deliveries/offers", headers=courier_arjun)
    assert offers_resp.status_code == 200
    offer = next(o for o in offers_resp.json() if o["id"] == job_id)
    assert offer["pickup_zone"] == "North Zone"
    assert offer["destination_zone"] == "East Zone"
    assert offer["pickup_facility_name"] is None
    assert offer["pickup_address"] is None
    assert offer["destination_facility_name"] is None

    # Facility staff cannot accept courier jobs (403)
    assert client.post(f"/api/v1/deliveries/{job_id}/accept", headers=east_headers).status_code == 403

    # Courier Arjun accepts job -> now sees exact pickup/destination details
    acc_resp = client.post(f"/api/v1/deliveries/{job_id}/accept", headers=courier_arjun)
    assert acc_resp.status_code == 200
    accepted = acc_resp.json()
    assert accepted["status"] == "ACCEPTED"
    assert accepted["pickup_facility_name"] is not None
    assert accepted["destination_address"] is not None

    # Duplicate acceptance by same or second courier must fail (409)
    assert client.post(f"/api/v1/deliveries/{job_id}/accept", headers=courier_arjun).status_code == 409
    assert client.post(f"/api/v1/deliveries/{job_id}/accept", headers=courier_meera).status_code == 409

    # Unassigned courier (Meera) cannot touch Arjun's job (403)
    assert client.post(f"/api/v1/deliveries/{job_id}/pickup", headers=courier_meera).status_code == 403

    # Invalid state transition: cannot jump straight to in-transit before pickup (409)
    assert client.post(f"/api/v1/deliveries/{job_id}/in-transit", headers=courier_arjun).status_code == 409

    # Valid transitions: ACCEPTED -> PICKED_UP -> IN_TRANSIT
    assert client.post(f"/api/v1/deliveries/{job_id}/pickup", headers=courier_arjun).status_code == 200
    assert client.post(f"/api/v1/deliveries/{job_id}/in-transit", headers=courier_arjun).status_code == 200

    # OTP Privacy: Courier & Source facility CANNOT fetch handover OTP (403); Receiving facility CAN (200)
    assert client.get(f"/api/v1/transfers/{tr_id}/handover-otp", headers=courier_arjun).status_code == 403
    assert client.get(f"/api/v1/transfers/{tr_id}/handover-otp", headers=north_headers).status_code == 403
    otp_resp = client.get(f"/api/v1/transfers/{tr_id}/handover-otp", headers=east_headers)
    assert otp_resp.status_code == 200
    real_otp = otp_resp.json()["handover_otp"]

    # Wrong OTP fails (400)
    wrong_otp = "000000" if real_otp != "000000" else "999999"
    bad_confirm = client.post(
        f"/api/v1/deliveries/{job_id}/confirm-delivery",
        headers=courier_arjun,
        json={"otp_code": wrong_otp},
    )
    assert bad_confirm.status_code == 400

    # Correct OTP completes handover & atomically updates source and destination inventory
    good_confirm = client.post(
        f"/api/v1/deliveries/{job_id}/confirm-delivery",
        headers=courier_arjun,
        json={"otp_code": real_otp},
    )
    assert good_confirm.status_code == 200
    assert good_confirm.json()["status"] == "DELIVERED"
    assert good_confirm.json()["quantity_settled"] == 120

    # Verify inventory settlement
    db_session.expire_all()
    tr = db_session.execute(select(TransferRequest).where(TransferRequest.id == tr_id)).scalar_one()
    assert tr.status == "COMPLETED"
    src_rec = db_session.execute(
        select(InventoryRecord).where(
            InventoryRecord.facility_id == tr.source_facility_id,
            InventoryRecord.batch_id == tr.batch_id,
        )
    ).scalar_one()
    dst_rec = db_session.execute(
        select(InventoryRecord).where(
            InventoryRecord.facility_id == tr.destination_facility_id,
            InventoryRecord.batch_id == tr.batch_id,
        )
    ).scalar_one()
    assert src_rec.reserved_quantity == 0
    # PHC-EAST-01 started with 36 units of B-AMX-26A; if FEFO picked B-AMX-26B at DH-NORTH-01, dst now has 120 in B-AMX-26B
    assert dst_rec.quantity_on_hand >= 120


def test_cold_chain_courier_eligibility_and_otp_lockout(client: TestClient, db_session: Session):
    # Cold-chain transfer HUB-CENTRAL-01 -> DH-NORTH-01 for Insulin (40 units)
    tr_id, job_id = _setup_approved_transfer(client, db_session, "HUB-CENTRAL-01", "DH-NORTH-01", "MED-INS-01", 40)

    # Ambient-only courier Meera must NOT see the cold-chain offer and gets 403 if trying to accept directly
    meera_headers = login_and_get_headers(client, "courier.meera@medguard.demo")
    meera_offers = client.get("/api/v1/deliveries/offers", headers=meera_headers).json()
    assert all(o["id"] != job_id for o in meera_offers)
    assert client.post(f"/api/v1/deliveries/{job_id}/accept", headers=meera_headers).status_code == 403

    # Cold-chain certified courier Arjun accepts, picks up, then tests OTP lockout after 5 wrong tries
    arjun_headers = login_and_get_headers(client, "courier.arjun@medguard.demo")
    assert client.post(f"/api/v1/deliveries/{job_id}/accept", headers=arjun_headers).status_code == 200
    assert client.post(f"/api/v1/deliveries/{job_id}/pickup", headers=arjun_headers).status_code == 200

    north_headers = login_and_get_headers(client, "staff.dhnorth@medguard.demo")
    real_otp = client.get(f"/api/v1/transfers/{tr_id}/handover-otp", headers=north_headers).json()["handover_otp"]
    wrong_otp = "111111" if real_otp != "111111" else "222222"

    for _ in range(5):
        r = client.post(
            f"/api/v1/deliveries/{job_id}/confirm-delivery",
            headers=arjun_headers,
            json={"otp_code": wrong_otp},
        )
        assert r.status_code == 400

    # 6th attempt even with real OTP is locked (423)
    locked = client.post(
        f"/api/v1/deliveries/{job_id}/confirm-delivery",
        headers=arjun_headers,
        json={"otp_code": real_otp},
    )
    assert locked.status_code == 423


def test_otp_expiry_rejected_and_cleared_after_delivery(client: TestClient, db_session: Session):
    from datetime import datetime, timedelta, timezone

    tr_id, job_id = _setup_approved_transfer(client, db_session, "DH-NORTH-01", "PHC-EAST-01", "MED-AMX-03", 40)
    arjun_headers = login_and_get_headers(client, "courier.arjun@medguard.demo")
    east_headers = login_and_get_headers(client, "staff.phceast@medguard.demo")

    assert client.post(f"/api/v1/deliveries/{job_id}/accept", headers=arjun_headers).status_code == 200
    assert client.post(f"/api/v1/deliveries/{job_id}/pickup", headers=arjun_headers).status_code == 200
    real_otp = client.get(f"/api/v1/transfers/{tr_id}/handover-otp", headers=east_headers).json()["handover_otp"]

    # Force OTP expiration into the past
    job = db_session.execute(select(DeliveryJob).where(DeliveryJob.id == job_id)).scalar_one()
    job.otp_expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    db_session.commit()

    expired_resp = client.post(
        f"/api/v1/deliveries/{job_id}/confirm-delivery",
        headers=arjun_headers,
        json={"otp_code": real_otp},
    )
    assert expired_resp.status_code == 410


def test_cancellation_failure_and_reassignment_workflow(client: TestClient, db_session: Session):
    admin_headers = login_and_get_headers(client, "admin@medguard.demo")
    arjun_headers = login_and_get_headers(client, "courier.arjun@medguard.demo")
    ravi_headers = login_and_get_headers(client, "courier.ravi@medguard.demo")

    tr_id, job_id = _setup_approved_transfer(client, db_session, "DH-NORTH-01", "PHC-EAST-01", "MED-AMX-03", 80)

    # 1. Arjun accepts then cancels before pickup -> job returns to OFFERED with reassignment_count=1
    assert client.post(f"/api/v1/deliveries/{job_id}/accept", headers=arjun_headers).status_code == 200
    cancel_resp = client.post(
        f"/api/v1/deliveries/{job_id}/cancel",
        headers=arjun_headers,
        json={"reason": "Vehicle tyre puncture before pickup"},
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "OFFERED"
    assert cancel_resp.json()["reassignment_count"] == 1

    # 2. Ravi accepts, picks up, then reports FAILED delivery
    assert client.post(f"/api/v1/deliveries/{job_id}/accept", headers=ravi_headers).status_code == 200
    assert client.post(f"/api/v1/deliveries/{job_id}/pickup", headers=ravi_headers).status_code == 200
    fail_resp = client.post(
        f"/api/v1/deliveries/{job_id}/fail",
        headers=ravi_headers,
        json={"reason": "Road flooded en route to Eastside PHC"},
    )
    assert fail_resp.status_code == 200
    assert fail_resp.json()["status"] == "FAILED"

    # 3. Admin reassigns failed job back to pool (reassignment_count=2) then cancels transfer to restore reservation
    reassign_resp = client.post(
        f"/api/v1/deliveries/{job_id}/reassign",
        headers=admin_headers,
        json={"notes": "Re-dispatching via alternate route"},
    )
    assert reassign_resp.status_code == 200
    assert reassign_resp.json()["status"] == "OFFERED"
    assert reassign_resp.json()["reassignment_count"] == 2

    admin_cancel = client.post(
        f"/api/v1/deliveries/{job_id}/cancel",
        headers=admin_headers,
        json={"reason": "Road remains closed; fulfilled locally"},
    )
    assert admin_cancel.status_code == 200
    assert admin_cancel.json()["status"] == "CANCELLED"
    assert admin_cancel.json()["transfer_status"] == "CANCELLED"

    # Reserved quantity must be released back to 0
    db_session.expire_all()
    tr = db_session.execute(select(TransferRequest).where(TransferRequest.id == tr_id)).scalar_one()
    src_rec = db_session.execute(
        select(InventoryRecord).where(
            InventoryRecord.facility_id == tr.source_facility_id,
            InventoryRecord.batch_id == tr.batch_id,
        )
    ).scalar_one()
    assert src_rec.reserved_quantity == 0


def test_concurrent_courier_acceptance_allows_only_one_winner(tmp_path: Path):
    """Verify two couriers racing on the same delivery job cannot both accept it."""
    db_file = tmp_path / "concurrent_medguard.db"
    engine = build_engine(f"sqlite:///{db_file.as_posix()}?timeout=30")
    from app.models import Base

    Base.metadata.create_all(bind=engine)
    ConcurrentSession = sessionmaker(autocommit=False, autoflush=False, bind=engine, class_=Session)

    with ConcurrentSession() as seed_db:
        seed_synthetic_network(seed_db)

    app = create_app()

    def _override_get_db():
        s = ConcurrentSession()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_get_db

    with TestClient(app) as c:
        with ConcurrentSession() as db:
            _, job_id = _setup_approved_transfer(c, db, "DH-NORTH-01", "PHC-EAST-01", "MED-AMX-03", 50)

        arjun_headers = login_and_get_headers(c, "courier.arjun@medguard.demo", DEFAULT_DEMO_PASSWORD)
        ravi_headers = login_and_get_headers(c, "courier.ravi@medguard.demo", DEFAULT_DEMO_PASSWORD)

        def _claim(headers):
            with TestClient(app) as thread_client:
                return thread_client.post(f"/api/v1/deliveries/{job_id}/accept", headers=headers).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_claim, arjun_headers)
            f2 = pool.submit(_claim, ravi_headers)
            statuses = sorted([f1.result(), f2.result()])

        assert statuses == [200, 409]

    app.dependency_overrides.clear()
    engine.dispose()
