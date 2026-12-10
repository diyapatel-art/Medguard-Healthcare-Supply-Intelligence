"""Reproducible Scale & Performance Benchmark (Section 7).

Benchmarks Stockout Prediction, Expiry/FEFO, Redistribution Evaluation,
Digital Twin Simulation, and FastAPI HTTP endpoints across 5, 25, 100, and 500
facilities while measuring runtime, SQL query count, and Python heap memory.
"""

import csv
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import tracemalloc

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.database import build_engine, get_db
from app.core.rbac import RoleName
from app.core.security import hash_password
from app.main import create_app
from app.models import Base
from app.models.auth import Role, User
from app.models.facility import HealthcareFacility, Supplier
from app.models.inventory import ConsumptionHistory, InventoryRecord
from app.models.medicine import Medicine, MedicineBatch
from app.models.operations import CourierProfile
from app.services.expiry_service import analyze_expiry_and_fefo
from app.services.network_simulation_service import run_network_simulation
from app.services.redistribution_service import evaluate_redistribution_options
from app.services.stockout_service import list_stockout_predictions


SCALES = [
    {"facilities": 5, "medicines": 8, "meds_per_facility": 5},
    {"facilities": 25, "medicines": 12, "meds_per_facility": 5},
    {"facilities": 100, "medicines": 16, "meds_per_facility": 5},
    {"facilities": 500, "medicines": 20, "meds_per_facility": 5},
]


def _seed_scaled_network(db: Session, n_fac: int, n_med: int, meds_per_fac: int) -> tuple[int, int, int]:
    """Generate deterministic synthetic network of size n_fac cleanly."""
    now = datetime.now(timezone.utc)
    today = now.date()

    admin_role = Role(name=RoleName.ADMIN, description="Admin")
    courier_role = Role(name=RoleName.COURIER, description="Courier")
    db.add_all([admin_role, courier_role])
    db.flush()

    pw_hash = hash_password("ScaleBench#2026")
    admin_u = User(
        email="admin@bench.demo",
        full_name="Scale Admin",
        password_hash=pw_hash,
        role_id=admin_role.id,
        is_active=True,
    )
    courier_u = User(
        email="courier@bench.demo",
        full_name="Scale Courier",
        password_hash=pw_hash,
        role_id=courier_role.id,
        is_active=True,
    )
    db.add_all([admin_u, courier_u])
    db.flush()

    db.add(
        CourierProfile(
            user_id=courier_u.id,
            courier_code="COUR-SCALE-1",
            vehicle_type="REFRIGERATED_TRUCK",
            max_capacity_units=5000,
            cold_chain_certified=True,
            controlled_substance_certified=True,
            is_available=True,
            simulated_zone="Zone 0",
            simulated_latitude=12.97,
            simulated_longitude=77.59,
        )
    )

    sup = Supplier(
        supplier_code="SUP-SCALE-01",
        name="Scale Supplier [SYNTHETIC]",
        average_lead_time_days=4,
        reliability_score=0.92,
        supports_cold_chain=True,
        is_active=True,
    )
    db.add(sup)
    db.flush()

    facilities: list[HealthcareFacility] = []
    for i in range(n_fac):
        ftype = "WAREHOUSE" if i == 0 else ("DISTRICT_HOSPITAL" if i % 10 == 0 else "PHC")
        fac = HealthcareFacility(
            facility_code=f"FAC-SC-{i:04d}",
            name=f"Scale Facility {i} [SYNTHETIC]",
            facility_type=ftype,
            district="Benchmark District",
            region_zone=f"Zone {i % 5}",
            address_summary="Synthetic Scale Location",
            latitude=12.85 + (i % 25) * 0.015,
            longitude=77.45 + (i // 25) * 0.015,
            cold_chain_capable=(i % 3 != 2),
            storage_capacity_units=10000,
            is_synthetic_demo=True,
            is_active=True,
        )
        facilities.append(fac)
    db.add_all(facilities)
    db.flush()

    medicines: list[Medicine] = []
    batches: list[MedicineBatch] = []
    for m in range(n_med):
        med = Medicine(
            medicine_code=f"MED-SC-{m:03d}",
            name=f"Scale Medicine {m}",
            generic_name="Generic",
            category="Essential",
            dosage_form="Tablet",
            unit="units",
            storage_requirement="COLD_CHAIN" if m % 5 == 0 else "AMBIENT",
            unit_cost_inr=12.0,
            is_essential=True,
            min_shelf_life_days_for_transfer=30,
        )
        medicines.append(med)
    db.add_all(medicines)
    db.flush()

    for m, med in enumerate(medicines):
        batches.append(
            MedicineBatch(
                medicine_id=med.id,
                supplier_id=sup.id,
                batch_number=f"B-SC-{m:03d}",
                manufacturing_date=today - timedelta(days=90),
                expiry_date=today + timedelta(days=60 if m % 4 == 0 else 280),
                is_valid=True,
            )
        )
    db.add_all(batches)
    db.flush()

    inv_records: list[InventoryRecord] = []
    cons_rows: list[ConsumptionHistory] = []
    # Keep warehouse (idx=0) well-stocked as donor, alternate urgent/surplus across clinics
    for i, fac in enumerate(facilities):
        for offset_m in range(meds_per_fac):
            m_idx = (i + offset_m) % n_med
            med = medicines[m_idx]
            batch = batches[m_idx]
            is_urgent = (i % 4 == 1) and offset_m == 0
            qty = 25 if is_urgent else (2000 if fac.facility_type == "WAREHOUSE" else 420)
            inv_records.append(
                InventoryRecord(
                    facility_id=fac.id,
                    medicine_id=med.id,
                    batch_id=batch.id,
                    quantity_on_hand=qty,
                    reserved_quantity=0,
                    safety_stock_level=60,
                    last_verified_at=now - timedelta(days=2),
                    verification_status="VERIFIED",
                    is_transferable_confirmed=True,
                )
            )
            daily_rate = 15 if is_urgent else 8
            for d_off in range(1, 31):
                cons_rows.append(
                    ConsumptionHistory(
                        facility_id=fac.id,
                        medicine_id=med.id,
                        usage_date=today - timedelta(days=d_off),
                        quantity_consumed=daily_rate + ((d_off + i) % 3) - 1,
                        is_synthetic_demo=True,
                    )
                )
    db.bulk_save_objects(inv_records)
    db.bulk_save_objects(cons_rows)
    db.commit()
    return facilities[1].id, medicines[0].id, admin_u.id


def _measure_call(engine, fn):
    query_count = 0

    def _count_sql(*_args, **_kwargs):
        nonlocal query_count
        query_count += 1

    event.listen(engine, "before_cursor_execute", _count_sql)
    tracemalloc.start()
    t0 = time.perf_counter()
    try:
        res = fn()
    finally:
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        _curr, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        event.remove(engine, "before_cursor_execute", _count_sql)
    return elapsed_ms, query_count, round(peak_bytes / (1024 * 1024), 2), res


def run_benchmark(out_dir: Path) -> list[dict]:
    os.environ["MEDGUARD_ENV"] = "test"
    os.environ["MEDGUARD_RATE_LIMIT_ENABLED"] = "false"
    get_settings.cache_clear()

    results: list[dict] = []

    for scale in SCALES:
        n_fac = scale["facilities"]
        n_med = scale["medicines"]
        m_per = scale["meds_per_facility"]

        with tempfile.TemporaryDirectory() as tmpd:
            db_path = Path(tmpd) / f"scale_{n_fac}.db"
            engine = build_engine(f"sqlite:///{db_path.as_posix()}")
            Base.metadata.create_all(bind=engine)
            SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, class_=Session)

            with SessionLocal() as seed_db:
                urgent_fac_id, target_med_id, admin_id = _seed_scaled_network(seed_db, n_fac, n_med, m_per)

            app = create_app()

            def _override():
                s = SessionLocal()
                try:
                    yield s
                finally:
                    s.close()

            app.dependency_overrides[get_db] = _override

            with SessionLocal() as bench_db:
                # 1. Service benchmarks
                ms, qcnt, mem_mb, preds = _measure_call(engine, lambda: list_stockout_predictions(bench_db))
                results.append(
                    {
                        "facilities": n_fac,
                        "medicines": n_med,
                        "inventory_records": n_fac * m_per,
                        "consumption_rows": n_fac * m_per * 30,
                        "operation": "service:list_stockout_predictions",
                        "elapsed_ms": ms,
                        "sql_queries": qcnt,
                        "peak_python_mb": mem_mb,
                        "items_processed": len(preds),
                    }
                )

                ms, qcnt, mem_mb, exps = _measure_call(engine, lambda: analyze_expiry_and_fefo(bench_db, horizon_days=90))
                results.append(
                    {
                        "facilities": n_fac,
                        "medicines": n_med,
                        "inventory_records": n_fac * m_per,
                        "consumption_rows": n_fac * m_per * 30,
                        "operation": "service:analyze_expiry_and_fefo",
                        "elapsed_ms": ms,
                        "sql_queries": qcnt,
                        "peak_python_mb": mem_mb,
                        "items_processed": len(exps),
                    }
                )

                ms, qcnt, mem_mb, plan = _measure_call(
                    engine,
                    lambda: evaluate_redistribution_options(
                        bench_db, receiving_facility_id=urgent_fac_id, medicine_id=target_med_id
                    ),
                )
                results.append(
                    {
                        "facilities": n_fac,
                        "medicines": n_med,
                        "inventory_records": n_fac * m_per,
                        "consumption_rows": n_fac * m_per * 30,
                        "operation": "service:evaluate_redistribution_options",
                        "elapsed_ms": ms,
                        "sql_queries": qcnt,
                        "peak_python_mb": mem_mb,
                        "items_processed": len(plan["recommended_sources"]) + len(plan["rejected_sources"]),
                    }
                )

                ms, qcnt, mem_mb, sim = _measure_call(
                    engine,
                    lambda: run_network_simulation(
                        bench_db,
                        name=f"Scale {n_fac} Twin",
                        scenario_type="DEMAND_SPIKE",
                        demand_multiplier=2.5,
                        apply_interventions=True,
                        actor_user_id=admin_id,
                    ),
                )
                results.append(
                    {
                        "facilities": n_fac,
                        "medicines": n_med,
                        "inventory_records": n_fac * m_per,
                        "consumption_rows": n_fac * m_per * 30,
                        "operation": "service:run_network_simulation",
                        "elapsed_ms": ms,
                        "sql_queries": qcnt,
                        "peak_python_mb": mem_mb,
                        "items_processed": len(sim["affected_pairs"]),
                    }
                )

            # 2. HTTP API response latency
            with TestClient(app) as tc:
                tok = tc.post("/api/v1/auth/login", json={"email": "admin@bench.demo", "password": "ScaleBench#2026"}).json()["access_token"]
                hdrs = {"Authorization": f"Bearer {tok}"}

                for label, method, url, payload in [
                    ("api:GET_/stockout-predictions", "GET", "/api/v1/intelligence/stockout-predictions", None),
                    ("api:POST_/simulations/network", "POST", "/api/v1/simulations/network", {"name": f"API Scale {n_fac}", "scenario_type": "DEMAND_SPIKE", "demand_multiplier": 2.0}),
                ]:
                    def _req():
                        if method == "GET":
                            r = tc.get(url, headers=hdrs)
                        else:
                            r = tc.post(url, headers=hdrs, json=payload)
                        assert r.status_code == 200
                        return len(r.content)

                    ms, qcnt, mem_mb, resp_bytes = _measure_call(engine, _req)
                    results.append(
                        {
                            "facilities": n_fac,
                            "medicines": n_med,
                            "inventory_records": n_fac * m_per,
                            "consumption_rows": n_fac * m_per * 30,
                            "operation": label,
                            "elapsed_ms": ms,
                            "sql_queries": qcnt,
                            "peak_python_mb": mem_mb,
                            "items_processed": resp_bytes,
                        }
                    )

            app.dependency_overrides.clear()
            engine.dispose()

    csv_path = out_dir / "performance_results.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(results[0].keys()))
        writer.writeheader()
        writer.writerows(results)
    return results


if __name__ == "__main__":
    bm_dir = Path(__file__).resolve().parents[1]
    out = run_benchmark(bm_dir)
    print(json.dumps(out, indent=2))
