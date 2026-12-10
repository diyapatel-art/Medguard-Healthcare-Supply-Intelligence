"""Automated tests for Module 1: Inventory Truth Engine (all 5 checks + critical rule)."""

from datetime import date, datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.facility import HealthcareFacility
from app.models.inventory import InventoryRecord, InventoryValidationIssue
from app.models.medicine import Medicine, MedicineBatch
from app.services.truth_engine import (
    IssueType,
    VerificationStatus,
    get_confirmed_transferable_stock,
    run_truth_engine_scan,
)
from tests.conftest import login_and_get_headers


def _get_ids(db: Session, facility_code: str, medicine_code: str, batch_number: str) -> tuple[int, int, int]:
    fac = db.execute(select(HealthcareFacility).where(HealthcareFacility.facility_code == facility_code)).scalar_one()
    med = db.execute(select(Medicine).where(Medicine.medicine_code == medicine_code)).scalar_one()
    batch = db.execute(select(MedicineBatch).where(MedicineBatch.batch_number == batch_number)).scalar_one()
    return fac.id, med.id, batch.id


def test_check_1_impossible_negative_stock_rejected_and_logged(client: TestClient, db_session: Session):
    headers = login_and_get_headers(client, "staff.phceast@medguard.demo")
    fac_id, med_id, batch_id = _get_ids(db_session, "PHC-EAST-01", "MED-AMX-03", "B-AMX-26A")

    # PHC-EAST-01 starts with 36 units of Amoxicillin; consuming 61 would yield -25 units
    resp = client.post(
        "/api/v1/inventory/transactions",
        headers=headers,
        json={
            "transaction_ref": "TX-NEG-001",
            "facility_id": fac_id,
            "medicine_id": med_id,
            "batch_id": batch_id,
            "transaction_type": "CONSUMPTION",
            "quantity_delta": -61,
            "has_supporting_document": True,
            "reference_note": "Attempted negative stock deduction",
        },
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["issue_type"] == IssueType.IMPOSSIBLE_STOCK

    # Stock remains 36 (never negative)
    rec = db_session.execute(
        select(InventoryRecord).where(InventoryRecord.facility_id == fac_id, InventoryRecord.batch_id == batch_id)
    ).scalar_one()
    assert rec.quantity_on_hand == 36

    # Validation issue is persisted
    issue = db_session.execute(
        select(InventoryValidationIssue).where(
            InventoryValidationIssue.facility_id == fac_id,
            InventoryValidationIssue.issue_type == IssueType.IMPOSSIBLE_STOCK,
            InventoryValidationIssue.transaction_ref == "TX-NEG-001",
        )
    ).scalar_one()
    assert issue.severity == "CRITICAL"
    assert issue.status == "OPEN"

    # Also confirm DB CheckConstraint prevents negative quantity_on_hand directly
    rec.quantity_on_hand = -25
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_check_2_duplicate_transaction_prevented_and_logged(client: TestClient, db_session: Session):
    headers = login_and_get_headers(client, "staff.dhnorth@medguard.demo")
    fac_id, med_id, batch_id = _get_ids(db_session, "DH-NORTH-01", "MED-AMX-03", "B-AMX-26A")

    payload = {
        "transaction_ref": "RCPT-DUP-2026-001",
        "facility_id": fac_id,
        "medicine_id": med_id,
        "batch_id": batch_id,
        "transaction_type": "RECEIPT",
        "quantity_delta": 50,
        "has_supporting_document": True,
        "reference_note": "Verified supplier shipment",
    }
    first = client.post("/api/v1/inventory/transactions", headers=headers, json=payload)
    assert first.status_code == 201
    assert first.json()["new_quantity"] == 1000

    # Duplicate submission with identical transaction_ref must be blocked
    second = client.post("/api/v1/inventory/transactions", headers=headers, json=payload)
    assert second.status_code == 409
    assert second.json()["detail"]["issue_type"] == IssueType.DUPLICATE_TRANSACTION

    # Stock must NOT be double-counted
    rec = db_session.execute(
        select(InventoryRecord).where(InventoryRecord.facility_id == fac_id, InventoryRecord.batch_id == batch_id)
    ).scalar_one()
    assert rec.quantity_on_hand == 1000

    # Duplicate attempt issue recorded
    issue = db_session.execute(
        select(InventoryValidationIssue).where(
            InventoryValidationIssue.issue_type == IssueType.DUPLICATE_TRANSACTION,
            InventoryValidationIssue.transaction_ref == "RCPT-DUP-2026-001",
        )
    ).scalar_one()
    assert issue.severity == "HIGH"


def test_check_3_expiry_contradiction_blocks_batch_and_transferable_stock(client: TestClient, db_session: Session):
    headers = login_and_get_headers(client, "staff.chcwest@medguard.demo")
    fac_id, med_id, bad_batch_id = _get_ids(db_session, "CHC-WEST-01", "MED-SAL-08", "B-SAL-BAD")

    # Seed already includes B-SAL-BAD (mfg 2026-06-15, exp 2025-11-01) scanned at CHC-WEST-01
    bad_batch = db_session.execute(select(MedicineBatch).where(MedicineBatch.id == bad_batch_id)).scalar_one()
    assert bad_batch.is_valid is False

    # Critical rule: reported quantity is 140, confirmed transferable must be 0
    avail = client.get(
        f"/api/v1/inventory/transferable-availability?facility_id={fac_id}&medicine_id={med_id}",
        headers=headers,
    )
    assert avail.status_code == 200
    data = avail.json()
    assert data["total_reported_quantity"] == 140
    assert data["confirmed_transferable_quantity"] == 0
    assert data["excluded_unverified_quantity"] == 140

    # Also test creating a new batch via API with expiry <= manufacturing
    create_resp = client.post(
        "/api/v1/inventory/batches",
        headers=headers,
        json={
            "medicine_id": med_id,
            "batch_number": "B-SAL-CONTRA-99",
            "manufacturing_date": "2026-10-01",
            "expiry_date": "2026-09-01",
        },
    )
    assert create_resp.status_code == 201
    assert create_resp.json()["is_valid"] is False


def test_check_4_unusual_stock_jump_quarantined_and_excluded(client: TestClient, db_session: Session):
    headers = login_and_get_headers(client, "staff.phceast@medguard.demo")
    fac_id, med_id, _ = _get_ids(db_session, "PHC-EAST-01", "MED-PCM-05", "B-PCM-26A")

    # Seeded anomaly: PHC-EAST-01 Paracetamol jumped 20 -> 900 (+880) via undocumented ADJUSTMENT
    avail = client.get(
        f"/api/v1/inventory/transferable-availability?facility_id={fac_id}&medicine_id={med_id}",
        headers=headers,
    )
    assert avail.status_code == 200
    data = avail.json()
    assert data["total_reported_quantity"] == 900
    assert data["confirmed_transferable_quantity"] == 0
    assert data["excluded_unverified_quantity"] == 900

    # Issue exists
    issues_resp = client.get(
        f"/api/v1/truth-engine/issues?facility_id={fac_id}&issue_type={IssueType.UNUSUAL_STOCK_JUMP}",
        headers=headers,
    )
    assert issues_resp.status_code == 200
    assert len(issues_resp.json()) == 1

    # Contrast: A documented RECEIPT of +300 at DH-NORTH-01 is NOT flagged as an unusual jump
    admin_headers = login_and_get_headers(client, "admin@medguard.demo")
    dn_fac_id, dn_med_id, dn_batch_id = _get_ids(db_session, "DH-NORTH-01", "MED-PCM-05", "B-PCM-26A")
    legit_tx = client.post(
        "/api/v1/inventory/transactions",
        headers=admin_headers,
        json={
            "transaction_ref": "RCPT-DOC-PCM-001",
            "facility_id": dn_fac_id,
            "medicine_id": dn_med_id,
            "batch_id": dn_batch_id,
            "transaction_type": "RECEIPT",
            "quantity_delta": 300,
            "has_supporting_document": True,
            "reference_note": "PO-2026-881 invoice attached",
        },
    )
    assert legit_tx.status_code == 201
    assert legit_tx.json()["truth_engine_warnings"] == []


def test_check_5_stale_inventory_flagged_and_restored_after_verification(client: TestClient, db_session: Session):
    headers = login_and_get_headers(client, "staff.phcsouth@medguard.demo")
    fac_id, med_id, batch_id = _get_ids(db_session, "PHC-SOUTH-01", "MED-MET-06", "B-MET-26A")

    rec = db_session.execute(
        select(InventoryRecord).where(InventoryRecord.facility_id == fac_id, InventoryRecord.batch_id == batch_id)
    ).scalar_one()
    assert rec.verification_status == VerificationStatus.STALE
    assert rec.is_transferable_confirmed is False

    # Critical rule: stale stock must NOT be counted as confirmed transferable
    avail_before = get_confirmed_transferable_stock(db_session, fac_id, med_id)
    assert avail_before["total_reported_quantity"] == 480
    assert avail_before["confirmed_transferable_quantity"] == 0

    # Physical verification restores VERIFIED status and resolves stale issue
    verify_resp = client.post(
        f"/api/v1/inventory/{rec.id}/verify",
        headers=headers,
        json={"physical_counted_quantity": 475, "notes": "Physical shelf audit completed"},
    )
    assert verify_resp.status_code == 200
    assert verify_resp.json()["verification_status"] == VerificationStatus.VERIFIED
    assert verify_resp.json()["is_transferable_confirmed"] is True
    assert verify_resp.json()["confirmed_transferable_quantity"] == 475

    # Open STALE_INVENTORY issue is now RESOLVED
    open_stale = db_session.execute(
        select(InventoryValidationIssue).where(
            InventoryValidationIssue.inventory_record_id == rec.id,
            InventoryValidationIssue.issue_type == IssueType.STALE_INVENTORY,
            InventoryValidationIssue.status == "OPEN",
        )
    ).scalars().all()
    assert len(open_stale) == 0


def test_expired_batch_and_invalid_batch_cannot_be_verified_into_transferable(client: TestClient, db_session: Session):
    admin_headers = login_and_get_headers(client, "admin@medguard.demo")
    fac_id, med_id, bad_batch_id = _get_ids(db_session, "CHC-WEST-01", "MED-SAL-08", "B-SAL-BAD")

    rec = db_session.execute(
        select(InventoryRecord).where(InventoryRecord.facility_id == fac_id, InventoryRecord.batch_id == bad_batch_id)
    ).scalar_one()

    # Even if someone runs physical count on an INVALID batch, it must remain INVALID and non-transferable
    verify_resp = client.post(
        f"/api/v1/inventory/{rec.id}/verify",
        headers=admin_headers,
        json={"physical_counted_quantity": 140, "notes": "Counted physical boxes"},
    )
    assert verify_resp.status_code == 200
    assert verify_resp.json()["verification_status"] == VerificationStatus.INVALID
    assert verify_resp.json()["is_transferable_confirmed"] is False
    assert verify_resp.json()["confirmed_transferable_quantity"] == 0

    # Also check expired-by-date batch (valid mfg < exp, but exp < today) is excluded from transferable stock
    past_mfg = date.today() - timedelta(days=400)
    past_exp = date.today() - timedelta(days=5)
    exp_batch = MedicineBatch(
        medicine_id=med_id,
        batch_number="B-SAL-EXPIRED-01",
        manufacturing_date=past_mfg,
        expiry_date=past_exp,
        is_valid=True,
    )
    db_session.add(exp_batch)
    db_session.flush()
    db_session.add(
        InventoryRecord(
            facility_id=fac_id,
            medicine_id=med_id,
            batch_id=exp_batch.id,
            quantity_on_hand=90,
            safety_stock_level=10,
            last_verified_at=datetime.now(timezone.utc),
            verification_status=VerificationStatus.VERIFIED,
            is_transferable_confirmed=True,
        )
    )
    db_session.commit()

    avail = get_confirmed_transferable_stock(db_session, fac_id, med_id)
    assert avail["confirmed_transferable_quantity"] == 0

    # Scan remains deterministic
    scan = run_truth_engine_scan(db_session, facility_id=fac_id)
    assert scan["records_scanned"] >= 1
