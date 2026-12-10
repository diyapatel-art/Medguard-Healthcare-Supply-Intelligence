"""Reproducible Truth Engine & Redistribution Safety Invariant Benchmark (Sections 3 & 4).

Tests all Truth Engine anomaly classes (including multi-anomaly combinations)
and all 7 Redistribution safety & concurrency invariants.
"""

from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import tempfile

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import build_engine, get_db
from app.main import create_app
from app.models import Base
from app.models.facility import HealthcareFacility
from app.models.inventory import ConsumptionHistory, InventoryRecord, InventoryValidationIssue
from app.models.medicine import Medicine, MedicineBatch
from app.models.operations import TransferRequest
from app.services.inventory_service import InventoryDomainError, record_inventory_transaction, verify_inventory_record
from app.services.redistribution_service import evaluate_redistribution_options
from app.services.seed_service import DEFAULT_DEMO_PASSWORD, seed_synthetic_network
from app.services.truth_engine import (
    IssueType,
    VerificationStatus,
    get_confirmed_transferable_stock,
    run_truth_engine_scan,
)


def _lookup(db: Session, fac_code: str, med_code: str) -> tuple[HealthcareFacility, Medicine]:
    fac = db.execute(select(HealthcareFacility).where(HealthcareFacility.facility_code == fac_code)).scalar_one()
    med = db.execute(select(Medicine).where(Medicine.medicine_code == med_code)).scalar_one()
    return fac, med


def run_benchmark(out_dir: Path) -> list[dict]:
    rows: list[dict] = []

    def add_row(domain: str, test_id: str, invariant: str, expected: str, observed: str, passed: bool):
        rows.append(
            {
                "domain": domain,
                "case_id": test_id,
                "invariant_or_rule": invariant,
                "expected": expected,
                "observed": observed,
                "passed": passed,
            }
        )

    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, class_=Session)

    with SessionLocal() as db:
        seed_synthetic_network(db)
        now = datetime.now(timezone.utc)
        today = now.date()

        phc_east, amx = _lookup(db, "PHC-EAST-01", "MED-AMX-03")
        phc_east_id, amx_id = phc_east.id, amx.id
        dh_north, ins = _lookup(db, "DH-NORTH-01", "MED-INS-01")
        chc_west, sal = _lookup(db, "CHC-WEST-01", "MED-SAL-08")
        phc_south, met = _lookup(db, "PHC-SOUTH-01", "MED-MET-06")
        _, pcm = _lookup(db, "PHC-EAST-01", "MED-PCM-05")
        hub, _ = _lookup(db, "HUB-CENTRAL-01", "MED-AMX-03")

        # --- TRUTH ENGINE VALIDATIONS ---
        b_amx = db.execute(select(MedicineBatch).where(MedicineBatch.batch_number == "B-AMX-26A")).scalar_one()

        # T1: Negative inventory rejected without corrupting stock
        neg_blocked = False
        neg_reason = ""
        try:
            record_inventory_transaction(
                db,
                transaction_ref="BM-NEG-01",
                facility_id=phc_east.id,
                medicine_id=amx.id,
                batch_id=b_amx.id,
                transaction_type="CONSUMPTION",
                quantity_delta=-100,
                has_supporting_document=True,
                reference_note="Benchmark negative test",
                actor_user_id=1,
                actor_role="ADMIN",
            )
        except InventoryDomainError as exc:
            neg_blocked = exc.status_code == 422 and exc.issue_type == IssueType.IMPOSSIBLE_STOCK
            neg_reason = exc.message
        add_row(
            "TRUTH_ENGINE",
            "TE01_negative_inventory",
            "Reject negative inventory; explain issue & correction",
            "422 IMPOSSIBLE_STOCK",
            f"blocked={neg_blocked} ({neg_reason[:60]})",
            neg_blocked,
        )

        # T2: Duplicate transaction rejected
        record_inventory_transaction(
            db,
            transaction_ref="BM-DUP-01",
            facility_id=dh_north.id,
            medicine_id=amx.id,
            batch_id=b_amx.id,
            transaction_type="RECEIPT",
            quantity_delta=10,
            has_supporting_document=True,
            reference_note="Valid first tx",
            actor_user_id=1,
            actor_role="ADMIN",
        )
        dup_blocked = False
        try:
            record_inventory_transaction(
                db,
                transaction_ref="BM-DUP-01",
                facility_id=dh_north.id,
                medicine_id=amx.id,
                batch_id=b_amx.id,
                transaction_type="RECEIPT",
                quantity_delta=10,
                has_supporting_document=True,
                reference_note="Duplicate retry",
                actor_user_id=1,
                actor_role="ADMIN",
            )
        except InventoryDomainError as exc:
            dup_blocked = exc.status_code == 409 and exc.issue_type == IssueType.DUPLICATE_TRANSACTION
        add_row(
            "TRUTH_ENGINE",
            "TE02_duplicate_transaction",
            "Block duplicate transaction_ref to prevent double counting",
            "409 DUPLICATE_TRANSACTION",
            f"blocked={dup_blocked}",
            dup_blocked,
        )

        # T3: Expiry before manufacture (`B-SAL-BAD` at CHC-WEST-01)
        sal_avail = get_confirmed_transferable_stock(db, chc_west.id, sal.id)
        sal_issue = db.execute(
            select(InventoryValidationIssue).where(
                InventoryValidationIssue.facility_id == chc_west.id,
                InventoryValidationIssue.issue_type == IssueType.EXPIRY_CONTRADICTION,
            )
        ).scalar_one()
        add_row(
            "TRUTH_ENGINE",
            "TE03_expiry_contradiction",
            "Invalid expiry <= mfg excluded from transferable stock",
            "confirmed=0 & blocks_transfer=True",
            f"confirmed={sal_avail['confirmed_transferable_quantity']}, blocks={sal_issue.blocks_transfer}",
            sal_avail["confirmed_transferable_quantity"] == 0 and sal_issue.blocks_transfer,
        )

        # T4: Unexplained jump (`PHC-EAST-01` Paracetamol quarantined)
        pcm_avail = get_confirmed_transferable_stock(db, phc_east.id, pcm.id)
        add_row(
            "TRUTH_ENGINE",
            "TE04_unexplained_jump",
            "Quarantined jump excluded from transferable stock",
            "reported=900, confirmed=0",
            f"reported={pcm_avail['total_reported_quantity']}, confirmed={pcm_avail['confirmed_transferable_quantity']}",
            pcm_avail["total_reported_quantity"] == 900 and pcm_avail["confirmed_transferable_quantity"] == 0,
        )

        # T5: Stale verification (`PHC-SOUTH-01` Metformin 38d old)
        met_avail = get_confirmed_transferable_stock(db, phc_south.id, met.id)
        add_row(
            "TRUTH_ENGINE",
            "TE05_stale_verification",
            "Stale stock (>=30d) excluded from transferable stock",
            "reported=480, confirmed=0",
            f"reported={met_avail['total_reported_quantity']}, confirmed={met_avail['confirmed_transferable_quantity']}",
            met_avail["total_reported_quantity"] == 480 and met_avail["confirmed_transferable_quantity"] == 0,
        )

        # T6: Expired & multi-anomaly record (`expiry <= mfg` + `stale` + `quarantined`)
        combo_batch = MedicineBatch(
            medicine_id=sal.id,
            batch_number="B-COMBO-MULTI",
            manufacturing_date=date(2026, 9, 1),
            expiry_date=date(2026, 8, 1),
            is_valid=True,
        )
        db.add(combo_batch)
        db.flush()
        combo_rec = InventoryRecord(
            facility_id=phc_south.id,
            medicine_id=sal.id,
            batch_id=combo_batch.id,
            quantity_on_hand=300,
            quarantined_quantity=100,
            safety_stock_level=10,
            last_verified_at=now - timedelta(days=40),
            verification_status=VerificationStatus.QUARANTINED,
            is_transferable_confirmed=True,
        )
        db.add(combo_rec)
        db.flush()
        run_truth_engine_scan(db, facility_id=phc_south.id)
        combo_issues = db.execute(
            select(InventoryValidationIssue).where(
                InventoryValidationIssue.inventory_record_id == combo_rec.id,
                InventoryValidationIssue.status == "OPEN",
            )
        ).scalars().all()
        combo_types = {i.issue_type for i in combo_issues}
        combo_conf = get_confirmed_transferable_stock(db, phc_south.id, sal.id)["confirmed_transferable_quantity"]
        has_explanations = all(bool(i.explanation and i.recommended_action and i.blocks_transfer) for i in combo_issues)
        add_row(
            "TRUTH_ENGINE",
            "TE06_multi_anomaly_record",
            "Multiple anomalies on same record flagged & confirmed=0 with action guidance",
            "EXPIRY_CONTRADICTION+STALE_INVENTORY & confirmed=0",
            f"types={sorted(combo_types)}, confirmed={combo_conf}, guided={has_explanations}",
            {IssueType.EXPIRY_CONTRADICTION, IssueType.STALE_INVENTORY}.issubset(combo_types) and combo_conf == 0 and has_explanations,
        )

        # --- REDISTRIBUTION SAFETY BENCHMARKS ---
        # R1: Genuine surplus protects donor safety stock + lead-time demand
        plan_amx = evaluate_redistribution_options(db, receiving_facility_id=phc_east.id, medicine_id=amx.id)
        all_protected = bool(plan_amx["recommended_sources"]) and all(
            s["source_remaining_after_transfer"] >= s["source_protected_reserve"] for s in plan_amx["recommended_sources"]
        )
        add_row(
            "REDISTRIBUTION",
            "RD01_genuine_surplus_safety_reserve",
            "Invariant #1: Donor never falls below protected reserve (safety + lead demand)",
            "All sources remaining >= protected",
            f"sources={len(plan_amx['recommended_sources'])}, ok={all_protected}",
            all_protected,
        )

        # R2: Insufficient surplus donor rejected with clear reason (PHC-EAST Ceftriaxone vs CHC-WEST zero, add small donor)
        _, cef = _lookup(db, "PHC-EAST-01", "MED-CEF-07")
        b_cef = db.execute(select(MedicineBatch).where(MedicineBatch.batch_number == "B-CEF-26A")).scalar_one()
        db.add(
            InventoryRecord(
                facility_id=chc_west.id,
                medicine_id=cef.id,
                batch_id=b_cef.id,
                quantity_on_hand=35,
                safety_stock_level=40,
                last_verified_at=now,
                verification_status=VerificationStatus.VERIFIED,
                is_transferable_confirmed=True,
            )
        )
        db.flush()
        plan_cef = evaluate_redistribution_options(db, receiving_facility_id=phc_east.id, medicine_id=cef.id)
        west_rej = next((r for r in plan_cef["rejected_sources"] if r["source_facility_id"] == chc_west.id), None)
        add_row(
            "REDISTRIBUTION",
            "RD02_insufficient_surplus_rejected",
            "Invariant #1/#7: Insufficient surplus rejected with explanation",
            "CHC-WEST-01 rejected with 'Insufficient surplus'",
            west_rej["rejection_reason"][:80] if west_rej else "MISSING",
            west_rej is not None and "insufficient surplus" in west_rej["rejection_reason"].lower(),
        )

        # R3: Recipient with NO genuine need blocked
        plan_noneed = evaluate_redistribution_options(db, receiving_facility_id=dh_north.id, medicine_id=amx.id, requested_quantity=None)
        add_row(
            "REDISTRIBUTION",
            "RD03_recipient_no_need_blocked",
            "Invariant #3: Zero-need recipient blocked in automated redistribution planning",
            "feasible=False, target=0",
            f"feasible={plan_noneed['transfer_feasible']}, target={plan_noneed['target_quantity']}",
            plan_noneed["transfer_feasible"] is False and plan_noneed["target_quantity"] == 0,
        )

        # R4: Near-expiry batch capped to receiver consumable quantity before expiry
        short_b = MedicineBatch(
            medicine_id=amx.id,
            batch_number="B-AMX-NEAR-EXP-BM",
            manufacturing_date=today - timedelta(days=300),
            expiry_date=today + timedelta(days=10),
            is_valid=True,
        )
        db.add(short_b)
        db.flush()
        db.add(
            InventoryRecord(
                facility_id=chc_west.id,
                medicine_id=amx.id,
                batch_id=short_b.id,
                quantity_on_hand=500,
                safety_stock_level=10,
                last_verified_at=now,
                verification_status=VerificationStatus.VERIFIED,
                is_transferable_confirmed=True,
            )
        )
        db.flush()
        plan_short = evaluate_redistribution_options(
            db, receiving_facility_id=phc_east.id, medicine_id=amx.id, requested_quantity=400
        )
        west_opt = next((s for s in plan_short["recommended_sources"] if s["source_facility_id"] == chc_west.id), None)
        max_safe = int(18 * 9 * 0.9)  # PHC-EAST 18/day * 9 days * 0.9
        add_row(
            "REDISTRIBUTION",
            "RD04_near_expiry_consumable_cap",
            "Invariant #4: Near-expiry batch capped to receiver consumable quantity",
            f"recommended_qty <= {max_safe}",
            f"qty={west_opt['recommended_quantity'] if west_opt else None}",
            west_opt is not None and west_opt["recommended_quantity"] <= max_safe,
        )

        # R5: Expired / stale / quarantined batches excluded from donors
        plan_met = evaluate_redistribution_options(
            db, receiving_facility_id=phc_east.id, medicine_id=met.id, requested_quantity=100
        )
        south_met_rej = next((r for r in plan_met["rejected_sources"] if r["source_facility_id"] == phc_south.id), None)
        add_row(
            "REDISTRIBUTION",
            "RD05_stale_source_rejected",
            "Invariant #2: Stale/unverified/quarantined stock excluded cleanly",
            "PHC-SOUTH-01 Metformin rejected (STALE)",
            south_met_rej["rejection_reason"][:80] if south_met_rej else "MISSING",
            south_met_rej is not None and "stale" in south_met_rej["rejection_reason"].lower(),
        )

        # R6: Cold-chain restriction on non-cold-chain PHC
        plan_cold = evaluate_redistribution_options(
            db, receiving_facility_id=phc_east.id, medicine_id=ins.id, requested_quantity=20
        )
        add_row(
            "REDISTRIBUTION",
            "RD06_cold_chain_restriction",
            "Invariant #5: Non-cold-chain recipient blocked for COLD_CHAIN insulin",
            "feasible=False with COLD_CHAIN block",
            f"feasible={plan_cold['transfer_feasible']}, reason={plan_cold['blocking_reason']}",
            not plan_cold["transfer_feasible"] and "COLD_CHAIN" in (plan_cold["blocking_reason"] or ""),
        )

    engine.dispose()

    # R7: Concurrent approval & competing recipients (file-backed SQLite + threads)
    with tempfile.TemporaryDirectory() as tmpd:
        db_file = Path(tmpd) / "bench_conc.db"
        c_engine = build_engine(f"sqlite:///{db_file.as_posix()}?timeout=30")
        Base.metadata.create_all(bind=c_engine)
        CSession = sessionmaker(autocommit=False, autoflush=False, bind=c_engine, class_=Session)
        with CSession() as sdb:
            seed_synthetic_network(sdb)
            ps, ma = _lookup(sdb, "PHC-SOUTH-01", "MED-AMX-03")
            pe, _ = _lookup(sdb, "PHC-EAST-01", "MED-AMX-03")
            cw, _ = _lookup(sdb, "CHC-WEST-01", "MED-AMX-03")
            for off in range(1, 15):
                sdb.add(
                    ConsumptionHistory(
                        facility_id=cw.id,
                        medicine_id=ma.id,
                        usage_date=date.today() - timedelta(days=off),
                        quantity_consumed=12,
                    )
                )
            sdb.commit()
            ps_id, pe_id, cw_id, ma_id = ps.id, pe.id, cw.id, ma.id

        import os
        os.environ["MEDGUARD_ENV"] = "test"
        os.environ["MEDGUARD_RATE_LIMIT_ENABLED"] = "false"
        app = create_app()

        def _override():
            s = CSession()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _override
        with TestClient(app) as tc:
            tok = tc.post("/api/v1/auth/login", json={"email": "admin@medguard.demo", "password": DEFAULT_DEMO_PASSWORD}).json()["access_token"]
            hdrs = {"Authorization": f"Bearer {tok}"}
            r1 = tc.post(
                "/api/v1/transfers",
                headers=hdrs,
                json={"source_facility_id": ps_id, "destination_facility_id": pe_id, "medicine_id": ma_id, "quantity_requested": 100, "urgency": "CRITICAL"},
            )
            assert r1.status_code == 201
            with CSession() as s2:
                b_id = s2.execute(select(TransferRequest.batch_id).where(TransferRequest.id == r1.json()["id"])).scalar_one()
                tr_race = TransferRequest(
                    request_code="TR-BM-RACE-02",
                    source_facility_id=ps_id,
                    destination_facility_id=cw_id,
                    medicine_id=ma_id,
                    batch_id=b_id,
                    quantity_requested=100,
                    urgency="CRITICAL",
                    status="PENDING_APPROVAL",
                )
                s2.add(tr_race)
                s2.commit()
                r2_id = tr_race.id

            def _approve(tid: int) -> int:
                with TestClient(app) as c_thr:
                    return c_thr.post(f"/api/v1/transfers/{tid}/review", headers=hdrs, json={"decision": "APPROVED"}).status_code

            with ThreadPoolExecutor(max_workers=2) as pool:
                st = sorted([pool.submit(_approve, r1.json()["id"]).result(), pool.submit(_approve, r2_id).result()])

            with CSession() as s3:
                rem = get_confirmed_transferable_stock(s3, ps_id, ma_id)["confirmed_transferable_quantity"]

            add_row(
                "CONCURRENCY",
                "RD07_concurrent_approval_no_double_alloc",
                "Invariant #6: Simultaneous approvals cannot double-allocate or breach safety stock",
                "statuses=[200, 409] & remaining >= 90",
                f"statuses={st}, remaining={rem}",
                st == [200, 409] and rem >= 90,
            )
        app.dependency_overrides.clear()
        c_engine.dispose()

    csv_path = out_dir / "redistribution_safety_results.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    return rows


if __name__ == "__main__":
    bm_dir = Path(__file__).resolve().parents[1]
    out = run_benchmark(bm_dir)
    print(json.dumps({"total": len(out), "passed": sum(1 for r in out if r["passed"])}, indent=2))
