"""Automated tests for atomic inventory transactions and error handling."""

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.facility import HealthcareFacility
from app.models.inventory import InventoryRecord, InventoryTransaction
from app.models.medicine import Medicine, MedicineBatch
from tests.conftest import login_and_get_headers


def test_atomic_receipt_and_consumption_updates(client: TestClient, db_session: Session):
    headers = login_and_get_headers(client, "staff.dhnorth@medguard.demo")
    fac = db_session.execute(select(HealthcareFacility).where(HealthcareFacility.facility_code == "DH-NORTH-01")).scalar_one()
    med = db_session.execute(select(Medicine).where(Medicine.medicine_code == "MED-INS-01")).scalar_one()
    batch = db_session.execute(select(MedicineBatch).where(MedicineBatch.batch_number == "B-INS-26A")).scalar_one()

    # Initial Insulin at DH-NORTH-01 is 180
    receipt = client.post(
        "/api/v1/inventory/transactions",
        headers=headers,
        json={
            "transaction_ref": "RCPT-INS-1001",
            "facility_id": fac.id,
            "medicine_id": med.id,
            "batch_id": batch.id,
            "transaction_type": "RECEIPT",
            "quantity_delta": 40,
            "has_supporting_document": True,
            "reference_note": "Cold-chain receipt PO-991",
        },
    )
    assert receipt.status_code == 201
    assert receipt.json()["previous_quantity"] == 180
    assert receipt.json()["new_quantity"] == 220

    consumption = client.post(
        "/api/v1/inventory/transactions",
        headers=headers,
        json={
            "transaction_ref": "CONS-INS-1002",
            "facility_id": fac.id,
            "medicine_id": med.id,
            "batch_id": batch.id,
            "transaction_type": "CONSUMPTION",
            "quantity_delta": -15,
            "has_supporting_document": True,
            "reference_note": "Daily ward dispensing",
        },
    )
    assert consumption.status_code == 201
    assert consumption.json()["previous_quantity"] == 220
    assert consumption.json()["new_quantity"] == 205

    rec = db_session.execute(
        select(InventoryRecord).where(InventoryRecord.facility_id == fac.id, InventoryRecord.batch_id == batch.id)
    ).scalar_one()
    assert rec.quantity_on_hand == 205

    txs = db_session.execute(
        select(InventoryTransaction).where(InventoryTransaction.inventory_record_id == rec.id)
    ).scalars().all()
    assert len(txs) >= 3


def test_mismatched_batch_medicine_rejected_cleanly(client: TestClient, db_session: Session):
    headers = login_and_get_headers(client, "staff.dhnorth@medguard.demo")
    fac = db_session.execute(select(HealthcareFacility).where(HealthcareFacility.facility_code == "DH-NORTH-01")).scalar_one()
    med_amx = db_session.execute(select(Medicine).where(Medicine.medicine_code == "MED-AMX-03")).scalar_one()
    batch_ins = db_session.execute(select(MedicineBatch).where(MedicineBatch.batch_number == "B-INS-26A")).scalar_one()

    resp = client.post(
        "/api/v1/inventory/transactions",
        headers=headers,
        json={
            "transaction_ref": "TX-MISMATCH-001",
            "facility_id": fac.id,
            "medicine_id": med_amx.id,
            "batch_id": batch_ins.id,
            "transaction_type": "RECEIPT",
            "quantity_delta": 10,
            "has_supporting_document": True,
        },
    )
    assert resp.status_code == 404


def test_facility_scoped_batches_transactions_and_consumption_history(client: TestClient, db_session: Session):
    east_headers = login_and_get_headers(client, "staff.phceast@medguard.demo")
    dn = db_session.execute(select(HealthcareFacility).where(HealthcareFacility.facility_code == "DH-NORTH-01")).scalar_one()

    # Facility staff can read batches, own transactions, and own consumption history
    assert client.get("/api/v1/inventory/batches", headers=east_headers).status_code == 200
    tx_resp = client.get("/api/v1/inventory/transactions", headers=east_headers)
    assert tx_resp.status_code == 200
    assert len(tx_resp.json()) >= 1

    cons_resp = client.get("/api/v1/inventory/consumption-history", headers=east_headers)
    assert cons_resp.status_code == 200
    assert len(cons_resp.json()) >= 30

    # Cross-facility consumption history or transactions blocked (403)
    assert client.get(f"/api/v1/inventory/consumption-history?facility_id={dn.id}", headers=east_headers).status_code == 403
    assert client.get(f"/api/v1/inventory/transactions?facility_id={dn.id}", headers=east_headers).status_code == 403
