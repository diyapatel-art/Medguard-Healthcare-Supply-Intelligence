"""Automated security, authentication, RBAC, and audit logging tests."""

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.auth import AuditLog, User
from app.models.facility import HealthcareFacility
from app.models.inventory import InventoryRecord, InventoryValidationIssue
from tests.conftest import login_and_get_headers


def test_passwords_are_hashed_not_plaintext(db_session: Session):
    user = db_session.execute(select(User).where(User.email == "admin@medguard.demo")).scalar_one()
    assert user.password_hash.startswith("$argon2id$")
    assert "MedGuard#Demo2026" not in user.password_hash


def test_unauthenticated_requests_rejected(client: TestClient):
    assert client.get("/api/v1/facilities").status_code == 401
    assert client.get("/api/v1/inventory").status_code == 401
    assert client.get("/api/v1/truth-engine/issues").status_code == 401
    assert client.get("/api/v1/audit-logs").status_code == 401


def test_login_invalid_password_logged_and_rejected(client: TestClient, db_session: Session):
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@medguard.demo", "password": "WrongPassword123"},
    )
    assert resp.status_code == 401

    failed_log = db_session.execute(
        select(AuditLog).where(AuditLog.action == "AUTH_LOGIN_FAILED")
    ).scalar_one()
    assert failed_log.outcome == "DENIED"


def test_facility_staff_cannot_access_other_facility_or_admin_endpoints(client: TestClient, db_session: Session):
    east_headers = login_and_get_headers(client, "staff.phceast@medguard.demo")

    dh_north = db_session.execute(
        select(HealthcareFacility).where(HealthcareFacility.facility_code == "DH-NORTH-01")
    ).scalar_one()
    chc_west = db_session.execute(
        select(HealthcareFacility).where(HealthcareFacility.facility_code == "CHC-WEST-01")
    ).scalar_one()

    # Cross-facility GET facility -> 403
    assert client.get(f"/api/v1/facilities/{dh_north.id}", headers=east_headers).status_code == 403

    # Cross-facility inventory query -> 403
    assert client.get(f"/api/v1/inventory?facility_id={dh_north.id}", headers=east_headers).status_code == 403

    # Cross-facility truth engine issues -> 403
    assert client.get(f"/api/v1/truth-engine/issues?facility_id={chc_west.id}", headers=east_headers).status_code == 403

    # Cross-facility verification -> 403
    dn_rec = db_session.execute(
        select(InventoryRecord).where(InventoryRecord.facility_id == dh_north.id)
    ).scalars().first()
    assert (
        client.post(
            f"/api/v1/inventory/{dn_rec.id}/verify",
            headers=east_headers,
            json={"physical_counted_quantity": 100},
        ).status_code
        == 403
    )

    # Cross-facility Truth Engine issue resolution -> 403
    west_issue = db_session.execute(
        select(InventoryValidationIssue).where(InventoryValidationIssue.facility_id == chc_west.id)
    ).scalars().first()
    assert (
        client.post(
            f"/api/v1/truth-engine/issues/{west_issue.id}/resolve",
            headers=east_headers,
            json={"resolution_status": "ACKNOWLEDGED", "resolution_note": "Trying unauthorized access"},
        ).status_code
        == 403
    )

    # Admin-only audit logs -> 403
    assert client.get("/api/v1/audit-logs", headers=east_headers).status_code == 403


def test_courier_blocked_from_facility_inventory_and_admin_data(client: TestClient):
    courier_headers = login_and_get_headers(client, "courier.arjun@medguard.demo")

    # Privacy & RBAC rule: Couriers must NOT see hospital inventories, facility lists, or audit logs
    assert client.get("/api/v1/facilities", headers=courier_headers).status_code == 403
    assert client.get("/api/v1/medicines", headers=courier_headers).status_code == 403
    assert client.get("/api/v1/inventory", headers=courier_headers).status_code == 403
    assert client.get("/api/v1/truth-engine/issues", headers=courier_headers).status_code == 403
    assert client.get("/api/v1/audit-logs", headers=courier_headers).status_code == 403


def test_admin_can_access_network_and_audit_logs_and_malformed_input_rejected(client: TestClient):
    admin_headers = login_and_get_headers(client, "admin@medguard.demo")

    fac_resp = client.get("/api/v1/facilities", headers=admin_headers)
    assert fac_resp.status_code == 200
    assert len(fac_resp.json()) == 5

    audit_resp = client.get("/api/v1/audit-logs", headers=admin_headers)
    assert audit_resp.status_code == 200
    assert len(audit_resp.json()) >= 1

    # Malformed request validation -> 422
    bad_tx = client.post(
        "/api/v1/inventory/transactions",
        headers=admin_headers,
        json={"transaction_ref": "X", "facility_id": -5},
    )
    assert bad_tx.status_code == 422


def test_expired_jwt_rejected_and_production_default_secret_blocked():
    import os
    import pytest
    from app.core.config import get_settings
    from app.core.security import create_access_token, decode_access_token
    from app.main import create_app

    expired = create_access_token(subject="1", claims={"role": "ADMIN"}, expires_minutes=-1)
    with pytest.raises(ValueError):
        decode_access_token(expired)

    prev_env = os.environ.get("MEDGUARD_ENV")
    prev_secret = os.environ.get("MEDGUARD_SECRET_KEY")
    try:
        os.environ["MEDGUARD_ENV"] = "production"
        os.environ["MEDGUARD_SECRET_KEY"] = "dev-only-insecure-change-in-production-medguard-2026"
        get_settings.cache_clear()
        with pytest.raises(RuntimeError):
            create_app()
    finally:
        if prev_env is not None:
            os.environ["MEDGUARD_ENV"] = prev_env
        else:
            os.environ.pop("MEDGUARD_ENV", None)
        if prev_secret is not None:
            os.environ["MEDGUARD_SECRET_KEY"] = prev_secret
        else:
            os.environ.pop("MEDGUARD_SECRET_KEY", None)
        get_settings.cache_clear()
