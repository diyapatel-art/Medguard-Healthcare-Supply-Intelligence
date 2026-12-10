"""Milestone 4.5 Regression Tests: Security, Concurrency, Truth Engine, Scoping, Scale & A11y Checks."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import re

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import build_engine, get_db
from app.core.rate_limit import RateLimitMiddleware
from app.main import create_app
from app.models import Base
from app.models.auth import User
from app.models.facility import HealthcareFacility, Supplier
from app.models.inventory import (
    ConsumptionHistory,
    InventoryRecord,
    InventoryTransaction,
    InventoryValidationIssue,
)
from app.models.medicine import Medicine, MedicineBatch
from app.models.operations import DeliveryJob, ProcurementOrder, TransferRequest
from app.services.redistribution_service import evaluate_redistribution_options
from app.services.seed_service import DEFAULT_DEMO_PASSWORD, seed_synthetic_network
from app.services.stockout_service import predict_facility_medicine_stockout
from app.services.truth_engine import IssueType, VerificationStatus, get_confirmed_transferable_stock
from tests.conftest import login_and_get_headers


def _lookup(db: Session, fac_code: str, med_code: str) -> tuple[HealthcareFacility, Medicine]:
    fac = db.execute(select(HealthcareFacility).where(HealthcareFacility.facility_code == fac_code)).scalar_one()
    med = db.execute(select(Medicine).where(Medicine.medicine_code == med_code)).scalar_one()
    return fac, med


def _relative_luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))

    def _lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def _contrast_ratio(fg: str, bg: str) -> float:
    l1 = _relative_luminance(fg)
    l2 = _relative_luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def test_eva02_staff_cannot_self_clear_unusual_jump_or_drop_below_reserved(client: TestClient, db_session: Session):
    staff_east = login_and_get_headers(client, "staff.phceast@medguard.demo")
    admin_hdrs = login_and_get_headers(client, "admin@medguard.demo")
    phc_east, pcm = _lookup(db_session, "PHC-EAST-01", "MED-PCM-05")

    jump_issue = db_session.execute(
        select(InventoryValidationIssue).where(
            InventoryValidationIssue.facility_id == phc_east.id,
            InventoryValidationIssue.medicine_id == pcm.id,
            InventoryValidationIssue.issue_type == IssueType.UNUSUAL_STOCK_JUMP,
            InventoryValidationIssue.status == "OPEN",
        )
    ).scalar_one()
    rec = db_session.execute(
        select(InventoryRecord).where(InventoryRecord.id == jump_issue.inventory_record_id)
    ).scalar_one()

    # 1. FACILITY_STAFF blocked (403) from resolving UNUSUAL_STOCK_JUMP via /issues/{id}/resolve
    r_forbidden = client.post(
        f"/api/v1/truth-engine/issues/{jump_issue.id}/resolve",
        headers=staff_east,
        json={"resolution_status": "RESOLVED", "resolution_note": "Self-clearing jump", "corrected_quantity": 20},
    )
    assert r_forbidden.status_code == 403

    # 2. FACILITY_STAFF calling /inventory/{id}/verify must NOT un-quarantine an OPEN UNUSUAL_STOCK_JUMP
    r_verify = client.post(
        f"/api/v1/inventory/{rec.id}/verify",
        headers=staff_east,
        json={"physical_counted_quantity": 900, "notes": "Staff self-count"},
    )
    assert r_verify.status_code == 200
    assert r_verify.json()["is_transferable_confirmed"] is False
    assert r_verify.json()["verification_status"] == VerificationStatus.QUARANTINED
    assert get_confirmed_transferable_stock(db_session, phc_east.id, pcm.id)["confirmed_transferable_quantity"] == 0

    # 3. ADMIN cannot resolve an issue with corrected_quantity < reserved_quantity (409)
    rec.reserved_quantity = 50
    db_session.commit()
    r_reserved_conflict = client.post(
        f"/api/v1/truth-engine/issues/{jump_issue.id}/resolve",
        headers=admin_hdrs,
        json={"resolution_status": "RESOLVED", "resolution_note": "Too low", "corrected_quantity": 30},
    )
    assert r_reserved_conflict.status_code == 409

    # 4. ADMIN CAN resolve cleanly when corrected_quantity >= reserved_quantity
    r_admin_ok = client.post(
        f"/api/v1/truth-engine/issues/{jump_issue.id}/resolve",
        headers=admin_hdrs,
        json={"resolution_status": "RESOLVED", "resolution_note": "Audit confirmed 80", "corrected_quantity": 80},
    )
    assert r_admin_ok.status_code == 200
    assert r_admin_ok.json()["status"] == "RESOLVED"


def test_eva03_batches_facility_scoped_and_idempotent_shared_registration(client: TestClient, db_session: Session):
    east_hdrs = login_and_get_headers(client, "staff.phceast@medguard.demo")
    south_hdrs = login_and_get_headers(client, "staff.phcsouth@medguard.demo")
    admin_hdrs = login_and_get_headers(client, "admin@medguard.demo")

    dh_north, insulin = _lookup(db_session, "DH-NORTH-01", "MED-INS-01")
    # Create an exclusive batch belonging ONLY to DH-NORTH-01
    b_excl = client.post(
        f"/api/v1/inventory/batches?facility_id={dh_north.id}",
        headers=admin_hdrs,
        json={
            "medicine_id": insulin.id,
            "batch_number": "B-INS-DH-ONLY-99",
            "manufacturing_date": "2026-08-01",
            "expiry_date": "2027-08-01",
        },
    )
    assert b_excl.status_code == 201
    excl_id = b_excl.json()["id"]
    tx_excl = client.post(
        "/api/v1/inventory/transactions",
        headers=admin_hdrs,
        json={
            "transaction_ref": "RCPT-DH-EXCL-99",
            "facility_id": dh_north.id,
            "medicine_id": insulin.id,
            "batch_id": excl_id,
            "transaction_type": "RECEIPT",
            "quantity_delta": 50,
            "has_supporting_document": True,
        },
    )
    assert tx_excl.status_code == 201

    east_batches = client.get("/api/v1/inventory/batches", headers=east_hdrs)
    assert east_batches.status_code == 200
    east_batch_numbers = {b["batch_number"] for b in east_batches.json()}
    assert "B-INS-DH-ONLY-99" not in east_batch_numbers

    # Cross-facility shared valid batch registration is idempotent (no 409 DoS when dates match)
    _, amx = _lookup(db_session, "PHC-EAST-01", "MED-AMX-03")
    r_east = client.post(
        "/api/v1/inventory/batches",
        headers=east_hdrs,
        json={
            "medicine_id": amx.id,
            "batch_number": "B-SHARED-AMX-777",
            "manufacturing_date": "2026-07-01",
            "expiry_date": "2027-07-01",
        },
    )
    assert r_east.status_code == 201
    r_south_same = client.post(
        "/api/v1/inventory/batches",
        headers=south_hdrs,
        json={
            "medicine_id": amx.id,
            "batch_number": "B-SHARED-AMX-777",
            "manufacturing_date": "2026-07-01",
            "expiry_date": "2027-07-01",
        },
    )
    assert r_south_same.status_code == 201
    assert r_south_same.json()["id"] == r_east.json()["id"]

    # Conflicting expiry date on the same batch still fails with 409
    r_south_conflict = client.post(
        "/api/v1/inventory/batches",
        headers=south_hdrs,
        json={
            "medicine_id": amx.id,
            "batch_number": "B-SHARED-AMX-777",
            "manufacturing_date": "2026-07-01",
            "expiry_date": "2028-01-01",
        },
    )
    assert r_south_conflict.status_code == 409


def test_eva04_logout_revokes_jwt_and_atomic_otp_attempts_under_concurrency(tmp_path: Path):
    db_file = tmp_path / "eva04_security.db"
    engine = build_engine(f"sqlite:///{db_file.as_posix()}?timeout=30")
    Base.metadata.create_all(bind=engine)
    SessionMaker = sessionmaker(autocommit=False, autoflush=False, bind=engine, class_=Session)

    with SessionMaker() as seed_db:
        seed_synthetic_network(seed_db)

    app = create_app()

    def _override_db():
        s = SessionMaker()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as client:
        # 1. Login -> Me (200) -> Logout (200) -> Old token rejected (401) -> New login (200)
        east_hdrs = login_and_get_headers(client, "staff.phceast@medguard.demo", DEFAULT_DEMO_PASSWORD)
        assert client.get("/api/v1/auth/me", headers=east_hdrs).status_code == 200
        assert client.post("/api/v1/auth/logout", headers=east_hdrs).status_code == 200
        assert client.get("/api/v1/auth/me", headers=east_hdrs).status_code == 401

        east_hdrs_fresh = login_and_get_headers(client, "staff.phceast@medguard.demo", DEFAULT_DEMO_PASSWORD)
        assert client.get("/api/v1/auth/me", headers=east_hdrs_fresh).status_code == 200

        # 2. Create -> Approve -> Accept -> Pickup -> Concurrent wrong OTP attempts
        admin_hdrs = login_and_get_headers(client, "admin@medguard.demo", DEFAULT_DEMO_PASSWORD)
        courier_hdrs = login_and_get_headers(client, "courier.arjun@medguard.demo", DEFAULT_DEMO_PASSWORD)
        with SessionMaker() as s:
            dh_north, amx = _lookup(s, "DH-NORTH-01", "MED-AMX-03")
            phc_east, _ = _lookup(s, "PHC-EAST-01", "MED-AMX-03")
            dn_id, pe_id, med_id = dh_north.id, phc_east.id, amx.id

        tr_resp = client.post(
            "/api/v1/transfers",
            headers=east_hdrs_fresh,
            json={
                "source_facility_id": dn_id,
                "destination_facility_id": pe_id,
                "medicine_id": med_id,
                "quantity_requested": 30,
                "urgency": "HIGH",
            },
        )
        assert tr_resp.status_code == 201
        tr_id = tr_resp.json()["id"]
        app_resp = client.post(
            f"/api/v1/transfers/{tr_id}/review",
            headers=admin_hdrs,
            json={"decision": "APPROVED", "decision_notes": "EVA04 concurrent OTP test"},
        )
        assert app_resp.status_code == 200
        job_id = app_resp.json()["delivery_job_id"]
        assert client.post(f"/api/v1/deliveries/{job_id}/accept", headers=courier_hdrs).status_code == 200
        assert client.post(
            f"/api/v1/deliveries/{job_id}/pickup",
            headers=courier_hdrs,
            json={"notes": "Picked up"},
        ).status_code == 200

        def _bad_otp(_i: int) -> int:
            with TestClient(app) as tc:
                return tc.post(
                    f"/api/v1/transfers/{tr_id}/confirm-handover",
                    headers=east_hdrs_fresh,
                    json={"otp_code": "000000"},
                ).status_code

        with ThreadPoolExecutor(max_workers=4) as pool:
            statuses = list(pool.map(_bad_otp, range(4)))
        assert all(code in (400, 423) for code in statuses)

        with SessionMaker() as check_db:
            job = check_db.execute(select(DeliveryJob).where(DeliveryJob.id == job_id)).scalar_one()
            assert job.otp_attempts == 4

    app.dependency_overrides.clear()
    engine.dispose()


def test_eva05_cancelled_po_does_not_leak_supplier_lead_time_or_reliability(db_session: Session):
    phc_east, amx = _lookup(db_session, "PHC-EAST-01", "MED-AMX-03")
    today = date.today()

    slow_unreliable = Supplier(
        supplier_code="SUP-SLOW-CANCELLED",
        name="Cancelled Slow Supplier [SYNTHETIC]",
        average_lead_time_days=14,
        reliability_score=0.52,
        supports_cold_chain=True,
        is_active=True,
    )
    fast_reliable = Supplier(
        supplier_code="SUP-FAST-ACTIVE",
        name="Active Fast Supplier [SYNTHETIC]",
        average_lead_time_days=3,
        reliability_score=0.96,
        supports_cold_chain=True,
        is_active=True,
    )
    db_session.add_all([slow_unreliable, fast_reliable])
    db_session.flush()

    db_session.add_all(
        [
            ProcurementOrder(
                order_code="PO-EARLY-CANCELLED",
                facility_id=phc_east.id,
                medicine_id=amx.id,
                supplier_id=slow_unreliable.id,
                quantity_ordered=100,
                status="CANCELLED",
                expected_delivery_at=datetime.now(timezone.utc) + timedelta(days=1),
            ),
            ProcurementOrder(
                order_code="PO-LATER-ACTIVE",
                facility_id=phc_east.id,
                medicine_id=amx.id,
                supplier_id=fast_reliable.id,
                quantity_ordered=120,
                status="ORDERED",
                expected_delivery_at=datetime.now(timezone.utc) + timedelta(days=3),
            ),
        ]
    )
    db_session.commit()

    pred = predict_facility_medicine_stockout(db_session, facility=phc_east, medicine=amx)
    assert pred["supplier_lead_time_days"] == 3
    assert pred["supplier_reliability_score"] == 0.96


def test_eva06_alembic_cycle_with_token_version_and_bounded_proxy_rate_limiter(
    client: TestClient, tmp_path: Path, monkeypatch
):
    # 1. Verify fresh SQLite Alembic upgrade head -> downgrade base -> upgrade head succeeds cleanly
    alembic_db = tmp_path / "eva06_alembic.db"
    backend_dir = Path(__file__).resolve().parent.parent
    monkeypatch.setenv("MEDGUARD_DATABASE_URL", f"sqlite:///{alembic_db.as_posix()}")
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        cfg = Config(str(backend_dir / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend_dir / "alembic"))

        command.upgrade(cfg, "head")
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")

        from sqlalchemy import inspect

        eng = build_engine(f"sqlite:///{alembic_db.as_posix()}")
        user_cols = {c["name"] for c in inspect(eng).get_columns("users")}
        eng.dispose()
        assert "token_version" in user_cols
    finally:
        get_settings.cache_clear()

    # 2. Verify proxy IP parsing and bucket bound on RateLimitMiddleware
    from starlette.requests import Request as StarletteRequest

    mw = RateLimitMiddleware(client.app)
    req_xff = StarletteRequest(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/facilities",
            "headers": [(b"x-forwarded-for", b"203.0.113.10, 10.0.0.1")],
            "client": ("127.0.0.1", 12345),
        }
    )
    assert mw._extract_client_ip(req_xff) == "203.0.113.10"

    # Simulate bucket overflow cleanup
    for i in range(RateLimitMiddleware.MAX_BUCKETS + 50):
        mw._buckets[(f"198.51.100.{i}", "api")].append(0.0)
    mw._evict_stale_buckets(window_start=100.0)
    assert len(mw._buckets) <= RateLimitMiddleware.MAX_BUCKETS


def test_eva07_redistribution_o1_queries_and_list_pagination(client: TestClient, db_session: Session):
    # Count executed SQL statements during evaluate_redistribution_options
    engine = db_session.get_bind()
    executed_sql: list[str] = []

    def _count_sql(_conn, _cursor, statement, _params, _ctx, _many):
        executed_sql.append(statement)

    phc_east, amx = _lookup(db_session, "PHC-EAST-01", "MED-AMX-03")
    event.listen(engine, "before_cursor_execute", _count_sql)
    try:
        plan = evaluate_redistribution_options(db_session, receiving_facility_id=phc_east.id, medicine_id=amx.id)
    finally:
        event.remove(engine, "before_cursor_execute", _count_sql)

    assert plan["medicine_id"] == amx.id
    # Constant-order query plan (previously 23 queries via per-source N+1 calls)
    assert len(executed_sql) <= 16

    # Verify bounded pagination params on list routes
    admin_hdrs = login_and_get_headers(client, "admin@medguard.demo")
    inv_page = client.get("/api/v1/inventory?limit=3&offset=2", headers=admin_hdrs)
    assert inv_page.status_code == 200
    assert len(inv_page.json()) == 3

    batches_page = client.get("/api/v1/inventory/batches?limit=2&offset=1", headers=admin_hdrs)
    assert batches_page.status_code == 200
    assert len(batches_page.json()) == 2

    issues_page = client.get("/api/v1/truth-engine/issues?limit=2&offset=0", headers=admin_hdrs)
    assert issues_page.status_code == 200
    assert len(issues_page.json()) <= 2


def test_eva08_frontend_contrast_sidebar_visibility_and_dialog_heading():
    root = Path(__file__).resolve().parents[2]
    tokens_css = (root / "frontend" / "src" / "styles" / "tokens.css").read_text(encoding="utf-8")
    global_css = (root / "frontend" / "src" / "styles" / "global.css").read_text(encoding="utf-8")
    modal_tsx = (root / "frontend" / "src" / "components" / "ui" / "ModalDialog.tsx").read_text(encoding="utf-8")
    login_tsx = (root / "frontend" / "src" / "pages" / "LoginPage.tsx").read_text(encoding="utf-8")

    # Verify WCAG 2.1 AA >= 4.5:1 on all text tokens against light theme backgrounds
    tokens = dict(re.findall(r"(--[a-z-]+):\s*(#[0-9a-fA-F]{6})", tokens_css))
    for fg_key in ("--text-primary", "--text-secondary", "--text-muted"):
        for bg_key in ("--bg-canvas", "--bg-surface", "--bg-card", "--bg-muted"):
            ratio = _contrast_ratio(tokens[fg_key], tokens[bg_key])
            assert ratio >= 4.5, f"{fg_key} ({tokens[fg_key]}) vs {bg_key} ({tokens[bg_key]}) = {ratio:.2f}"

    assert "visibility: hidden;" in global_css
    assert "visibility: visible;" in global_css
    assert "<h1" not in modal_tsx
    assert "<h2" in modal_tsx
    assert "aria-invalid" in login_tsx
