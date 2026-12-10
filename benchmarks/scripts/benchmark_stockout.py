"""Reproducible Stockout Prediction Benchmark (Section 2).

Evaluates MEDGUARD's deterministic statistical forecasting engine against an
independent day-by-day ground-truth ledger with ZERO data leakage across all 10
required demand, supply, and data-quality scenario classes (20 test ledgers total).
"""

from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
import csv
import json
import math
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy.orm import Session, sessionmaker

from app.core.database import build_engine
from app.models import Base
from app.models.facility import HealthcareFacility, Supplier
from app.models.inventory import ConsumptionHistory, InventoryRecord
from app.models.medicine import Medicine, MedicineBatch
from app.models.operations import ProcurementOrder, TransferRequest
from app.services.stockout_service import predict_facility_medicine_stockout


PREDICTION_DATE = date(2026, 6, 15)
PREDICTION_DT = datetime(2026, 6, 15, 9, 0, tzinfo=timezone.utc)
HORIZON_DAYS = 60


@dataclass
class StockoutScenarioSpec:
    scenario_id: str
    category: str
    description: str
    initial_confirmed_stock: int
    excluded_unverified_stock: int
    safety_stock_level: int
    configured_lead_time_days: int
    actual_lead_time_days: int
    history_series_past_30d: list[tuple[int, int]]  # (days_before_t0, qty)
    future_daily_demand_60d: list[int]  # ground-truth demand for day 0..59 (NEVER visible to predictor)
    scheduled_incoming_known_at_t0: list[tuple[int, int, str]]  # (expected_day_offset, qty, kind=PO|TRANSFER)
    actual_incoming_arrivals: list[tuple[int, int]]  # (actual_day_offset, qty) ground truth arrival ledger
    unexpected_shrinkage_after_t0: list[tuple[int, int]]  # (day_offset, units_lost)


def simulate_ground_truth_ledger(spec: StockoutScenarioSpec) -> tuple[float | None, int, bool]:
    """Simulate independent ground-truth inventory ledger from t0 to t0 + HORIZON_DAYS."""
    arrivals_map: dict[int, int] = {}
    for d, q in spec.actual_incoming_arrivals:
        arrivals_map[d] = arrivals_map.get(d, 0) + q
    shrink_map: dict[int, int] = {}
    for d, q in spec.unexpected_shrinkage_after_t0:
        shrink_map[d] = shrink_map.get(d, 0) + q

    stock = float(spec.initial_confirmed_stock)
    stockout_day: float | None = None
    total_unmet_units = 0

    for day in range(HORIZON_DAYS):
        stock += float(arrivals_map.get(day, 0))
        stock = max(0.0, stock - float(shrink_map.get(day, 0)))
        demand = float(spec.future_daily_demand_60d[day])
        if demand <= 0:
            continue
        if stock <= 0.0:
            if stockout_day is None:
                stockout_day = float(day)
            total_unmet_units += int(demand)
        elif stock < demand:
            if stockout_day is None:
                stockout_day = round(day + (stock / demand), 1)
            total_unmet_units += int(math.ceil(demand - stock))
            stock = 0.0
        else:
            stock -= demand

    urgent_horizon = float(spec.configured_lead_time_days + 3)
    actually_urgent = stockout_day is not None and stockout_day <= urgent_horizon
    return stockout_day, total_unmet_units, actually_urgent


def build_scenarios() -> list[StockoutScenarioSpec]:
    """Create 20 deterministic synthetic benchmark ledgers spanning all 10 required classes."""
    scenarios: list[StockoutScenarioSpec] = []

    # 1. Stable daily demand (2 cases: critical runway + comfortable runway)
    scenarios.append(
        StockoutScenarioSpec(
            scenario_id="S01A_stable_critical",
            category="1_stable_demand",
            description="Constant 20 units/day consumption; 90 confirmed stock (ground-truth stockout day 4.5).",
            initial_confirmed_stock=90,
            excluded_unverified_stock=0,
            safety_stock_level=40,
            configured_lead_time_days=4,
            actual_lead_time_days=4,
            history_series_past_30d=[(d, 20) for d in range(1, 31)],
            future_daily_demand_60d=[20] * 60,
            scheduled_incoming_known_at_t0=[],
            actual_incoming_arrivals=[],
            unexpected_shrinkage_after_t0=[],
        )
    )
    scenarios.append(
        StockoutScenarioSpec(
            scenario_id="S01B_stable_safe",
            category="1_stable_demand",
            description="Constant 15 units/day consumption; 450 confirmed stock (runway 30.0d, non-urgent).",
            initial_confirmed_stock=450,
            excluded_unverified_stock=0,
            safety_stock_level=60,
            configured_lead_time_days=4,
            actual_lead_time_days=4,
            history_series_past_30d=[(d, 15) for d in range(1, 31)],
            future_daily_demand_60d=[15] * 60,
            scheduled_incoming_known_at_t0=[],
            actual_incoming_arrivals=[],
            unexpected_shrinkage_after_t0=[],
        )
    )

    # 2. Irregular and intermittent demand (logged zeros vs events-only unlogged zeros)
    intermittent_30d = [(d, 24 if d % 5 == 0 else 0) for d in range(1, 31)]  # avg 4.8/d
    intermittent_60d = [24 if (d + 1) % 5 == 0 else 0 for d in range(60)]
    scenarios.append(
        StockoutScenarioSpec(
            scenario_id="S02A_intermittent_with_zeros",
            category="2_intermittent_demand",
            description="Burst demand 24 units every 5 days with explicit 0-demand rows logged.",
            initial_confirmed_stock=50,
            excluded_unverified_stock=0,
            safety_stock_level=20,
            configured_lead_time_days=5,
            actual_lead_time_days=5,
            history_series_past_30d=intermittent_30d,
            future_daily_demand_60d=intermittent_60d,
            scheduled_incoming_known_at_t0=[],
            actual_incoming_arrivals=[],
            unexpected_shrinkage_after_t0=[],
        )
    )
    scenarios.append(
        StockoutScenarioSpec(
            scenario_id="S02B_intermittent_missing_zero_rows",
            category="2_intermittent_demand",
            description="Same intermittent demand EXCEPT only active dispensing days logged (no zero rows).",
            initial_confirmed_stock=120,
            excluded_unverified_stock=0,
            safety_stock_level=20,
            configured_lead_time_days=5,
            actual_lead_time_days=5,
            history_series_past_30d=[(d, q) for d, q in intermittent_30d if q > 0],
            future_daily_demand_60d=intermittent_60d,
            scheduled_incoming_known_at_t0=[],
            actual_incoming_arrivals=[],
            unexpected_shrinkage_after_t0=[],
        )
    )

    # 3. Sudden demand spikes
    scenarios.append(
        StockoutScenarioSpec(
            scenario_id="S03A_sudden_3x_spike",
            category="3_sudden_spike",
            description="Historical 10/day baseline followed by unannounced 3x outbreak spike (30/day) starting day 0.",
            initial_confirmed_stock=180,
            excluded_unverified_stock=0,
            safety_stock_level=40,
            configured_lead_time_days=5,
            actual_lead_time_days=5,
            history_series_past_30d=[(d, 10) for d in range(1, 31)],
            future_daily_demand_60d=[30] * 60,
            scheduled_incoming_known_at_t0=[],
            actual_incoming_arrivals=[],
            unexpected_shrinkage_after_t0=[],
        )
    )
    scenarios.append(
        StockoutScenarioSpec(
            scenario_id="S03B_recent_ramp_before_t0",
            category="3_sudden_spike",
            description="Demand jumped from 8/day to 24/day 5 days prior to prediction; elevated demand continues.",
            initial_confirmed_stock=110,
            excluded_unverified_stock=0,
            safety_stock_level=40,
            configured_lead_time_days=4,
            actual_lead_time_days=4,
            history_series_past_30d=[(d, 24 if d <= 5 else 8) for d in range(1, 31)],
            future_daily_demand_60d=[24] * 60,
            scheduled_incoming_known_at_t0=[],
            actual_incoming_arrivals=[],
            unexpected_shrinkage_after_t0=[],
        )
    )

    # 4. Seasonal demand patterns (sinusoidal cyclical demand)
    past_seasonal = [(d, max(2, int(round(16 + 10 * math.sin((30 - d) * 2 * math.pi / 14))))) for d in range(1, 31)]
    future_seasonal = [max(2, int(round(16 + 10 * math.sin((30 + d) * 2 * math.pi / 14)))) for d in range(60)]
    scenarios.append(
        StockoutScenarioSpec(
            scenario_id="S04A_seasonal_low_runway",
            category="4_seasonal_demand",
            description="Bi-weekly seasonal wave (6..26/day) peaking shortly after prediction date; 95 units on hand.",
            initial_confirmed_stock=95,
            excluded_unverified_stock=0,
            safety_stock_level=30,
            configured_lead_time_days=5,
            actual_lead_time_days=5,
            history_series_past_30d=past_seasonal,
            future_daily_demand_60d=future_seasonal,
            scheduled_incoming_known_at_t0=[],
            actual_incoming_arrivals=[],
            unexpected_shrinkage_after_t0=[],
        )
    )
    scenarios.append(
        StockoutScenarioSpec(
            scenario_id="S04B_seasonal_buffer_adequate",
            category="4_seasonal_demand",
            description="Same cyclical seasonal demand with 360 confirmed units (covers multiple cycles cleanly).",
            initial_confirmed_stock=360,
            excluded_unverified_stock=0,
            safety_stock_level=45,
            configured_lead_time_days=5,
            actual_lead_time_days=5,
            history_series_past_30d=past_seasonal,
            future_daily_demand_60d=future_seasonal,
            scheduled_incoming_known_at_t0=[],
            actual_incoming_arrivals=[],
            unexpected_shrinkage_after_t0=[],
        )
    )

    # 5. Supplier delays (PO expected day 3, delayed to day 9)
    scenarios.append(
        StockoutScenarioSpec(
            scenario_id="S05A_po_delayed_past_runout",
            category="5_supplier_delay",
            description="PO (+200) expected day 3 is delayed in transit until day 9 while initial stock covers 5.0d.",
            initial_confirmed_stock=100,
            excluded_unverified_stock=0,
            safety_stock_level=40,
            configured_lead_time_days=4,
            actual_lead_time_days=9,
            history_series_past_30d=[(d, 20) for d in range(1, 31)],
            future_daily_demand_60d=[20] * 60,
            scheduled_incoming_known_at_t0=[(3, 200, "PO")],
            actual_incoming_arrivals=[(9, 200)],
            unexpected_shrinkage_after_t0=[],
        )
    )
    scenarios.append(
        StockoutScenarioSpec(
            scenario_id="S05B_po_slight_delay_within_buffer",
            category="5_supplier_delay",
            description="PO (+200) expected day 2 arrives day 4; 140 units stock absorbs 2-day delay.",
            initial_confirmed_stock=140,
            excluded_unverified_stock=0,
            safety_stock_level=50,
            configured_lead_time_days=4,
            actual_lead_time_days=6,
            history_series_past_30d=[(d, 20) for d in range(1, 31)],
            future_daily_demand_60d=[20] * 60,
            scheduled_incoming_known_at_t0=[(2, 200, "PO")],
            actual_incoming_arrivals=[(4, 200)],
            unexpected_shrinkage_after_t0=[],
        )
    )

    # 6. Variable supplier lead times
    scenarios.append(
        StockoutScenarioSpec(
            scenario_id="S06A_variable_lead_time_understated",
            category="6_variable_lead_time",
            description="Supplier avg lead time listed as 4d, actual replenishment arrives day 9 (lead variability).",
            initial_confirmed_stock=130,
            excluded_unverified_stock=0,
            safety_stock_level=40,
            configured_lead_time_days=4,
            actual_lead_time_days=9,
            history_series_past_30d=[(d, 18 + (d % 3 - 1) * 3) for d in range(1, 31)],
            future_daily_demand_60d=[18] * 60,
            scheduled_incoming_known_at_t0=[],
            actual_incoming_arrivals=[],
            unexpected_shrinkage_after_t0=[],
        )
    )
    scenarios.append(
        StockoutScenarioSpec(
            scenario_id="S06B_variable_lead_time_with_po_jitter",
            category="6_variable_lead_time",
            description="High demand variance (5..27/day) plus PO expected day 5 arriving day 7.",
            initial_confirmed_stock=135,
            excluded_unverified_stock=0,
            safety_stock_level=30,
            configured_lead_time_days=5,
            actual_lead_time_days=7,
            history_series_past_30d=[(d, 27 if d % 2 == 0 else 5) for d in range(1, 31)],
            future_daily_demand_60d=[24 if d % 2 == 0 else 8 for d in range(60)],
            scheduled_incoming_known_at_t0=[(5, 160, "PO")],
            actual_incoming_arrivals=[(7, 160)],
            unexpected_shrinkage_after_t0=[],
        )
    )

    # 7. Unexpected inventory reductions (vial breakage / cold-chain excursion after t0 + Truth exclusion at t0)
    scenarios.append(
        StockoutScenarioSpec(
            scenario_id="S07A_unverified_excluded_plus_breakage",
            category="7_unexpected_reduction",
            description="240 reported units (140 invalid excluded at t0 -> 100 confirmed) + 40-unit cold-chain breakage on day 1.",
            initial_confirmed_stock=100,
            excluded_unverified_stock=140,
            safety_stock_level=30,
            configured_lead_time_days=4,
            actual_lead_time_days=4,
            history_series_past_30d=[(d, 15) for d in range(1, 31)],
            future_daily_demand_60d=[15] * 60,
            scheduled_incoming_known_at_t0=[],
            actual_incoming_arrivals=[],
            unexpected_shrinkage_after_t0=[(1, 40)],
        )
    )
    scenarios.append(
        StockoutScenarioSpec(
            scenario_id="S07B_quarantined_excluded_accurately",
            category="7_unexpected_reduction",
            description="900 total reported (880 quarantined jump excluded -> 20 confirmed) matching ground-truth shelf stock.",
            initial_confirmed_stock=20,
            excluded_unverified_stock=880,
            safety_stock_level=50,
            configured_lead_time_days=4,
            actual_lead_time_days=4,
            history_series_past_30d=[(d, 20) for d in range(1, 31)],
            future_daily_demand_60d=[20] * 60,
            scheduled_incoming_known_at_t0=[],
            actual_incoming_arrivals=[],
            unexpected_shrinkage_after_t0=[],
        )
    )

    # 8. Incoming procurement and transfer orders (arriving on time)
    scenarios.append(
        StockoutScenarioSpec(
            scenario_id="S08A_incoming_transfer_and_po",
            category="8_incoming_orders",
            description="45 confirmed on hand, 15/day burn, transfer (+60 day 0) and PO (+150 day 5) prevent shortage.",
            initial_confirmed_stock=45,
            excluded_unverified_stock=0,
            safety_stock_level=30,
            configured_lead_time_days=4,
            actual_lead_time_days=5,
            history_series_past_30d=[(d, 15) for d in range(1, 31)],
            future_daily_demand_60d=[15] * 60,
            scheduled_incoming_known_at_t0=[(0, 60, "TRANSFER"), (5, 150, "PO")],
            actual_incoming_arrivals=[(0, 60), (5, 150)],
            unexpected_shrinkage_after_t0=[],
        )
    )
    scenarios.append(
        StockoutScenarioSpec(
            scenario_id="S08B_incoming_too_small_for_gap",
            category="8_incoming_orders",
            description="30 confirmed stock, 20/day burn, PO (+50 arriving day 4) leaves day 1.5 gap before PO arrives.",
            initial_confirmed_stock=30,
            excluded_unverified_stock=0,
            safety_stock_level=40,
            configured_lead_time_days=4,
            actual_lead_time_days=4,
            history_series_past_30d=[(d, 20) for d in range(1, 31)],
            future_daily_demand_60d=[20] * 60,
            scheduled_incoming_known_at_t0=[(4, 50, "PO")],
            actual_incoming_arrivals=[(4, 50)],
            unexpected_shrinkage_after_t0=[],
        )
    )

    # 9. Low-stock and zero-stock conditions
    scenarios.append(
        StockoutScenarioSpec(
            scenario_id="S09A_zero_confirmed_stock",
            category="9_low_and_zero_stock",
            description="0 confirmed stock with active 12/day demand -> immediate stockout day 0.",
            initial_confirmed_stock=0,
            excluded_unverified_stock=0,
            safety_stock_level=30,
            configured_lead_time_days=4,
            actual_lead_time_days=4,
            history_series_past_30d=[(d, 12) for d in range(1, 31)],
            future_daily_demand_60d=[12] * 60,
            scheduled_incoming_known_at_t0=[],
            actual_incoming_arrivals=[],
            unexpected_shrinkage_after_t0=[],
        )
    )
    scenarios.append(
        StockoutScenarioSpec(
            scenario_id="S09B_critical_low_below_2d",
            category="9_low_and_zero_stock",
            description="22 confirmed stock at 15/day burn -> 1.5 days critical runway.",
            initial_confirmed_stock=22,
            excluded_unverified_stock=0,
            safety_stock_level=30,
            configured_lead_time_days=4,
            actual_lead_time_days=4,
            history_series_past_30d=[(d, 15) for d in range(1, 31)],
            future_daily_demand_60d=[15] * 60,
            scheduled_incoming_known_at_t0=[],
            actual_incoming_arrivals=[],
            unexpected_shrinkage_after_t0=[],
        )
    )

    # 10. Insufficient or unreliable historical data
    scenarios.append(
        StockoutScenarioSpec(
            scenario_id="S10A_zero_history_with_hidden_demand",
            category="10_insufficient_history",
            description="0 logged consumption history days at t0 while new clinic begins dispensing 14/day.",
            initial_confirmed_stock=70,
            excluded_unverified_stock=0,
            safety_stock_level=25,
            configured_lead_time_days=4,
            actual_lead_time_days=4,
            history_series_past_30d=[],
            future_daily_demand_60d=[14] * 60,
            scheduled_incoming_known_at_t0=[],
            actual_incoming_arrivals=[],
            unexpected_shrinkage_after_t0=[],
        )
    )
    scenarios.append(
        StockoutScenarioSpec(
            scenario_id="S10B_short_3day_noisy_history",
            category="10_insufficient_history",
            description="Only 3 historical days (4, 18, 8 -> mean 10/d, high sigma) while true steady rate is 10/d.",
            initial_confirmed_stock=100,
            excluded_unverified_stock=0,
            safety_stock_level=20,
            configured_lead_time_days=4,
            actual_lead_time_days=4,
            history_series_past_30d=[(1, 8), (2, 18), (3, 4)],
            future_daily_demand_60d=[10] * 60,
            scheduled_incoming_known_at_t0=[],
            actual_incoming_arrivals=[],
            unexpected_shrinkage_after_t0=[],
        )
    )

    return scenarios


def run_benchmark(out_dir: Path) -> dict:
    scenarios = build_scenarios()
    results = []

    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, class_=Session)

    for idx, spec in enumerate(scenarios, start=1):
        with SessionLocal() as db:
            # Clean minimal isolated entities for scenario
            sup = Supplier(
                supplier_code=f"SUP-BM-{idx}",
                name=f"Benchmark Supplier {idx} [SYNTHETIC]",
                average_lead_time_days=spec.configured_lead_time_days,
                reliability_score=0.9,
                supports_cold_chain=True,
                is_active=True,
            )
            fac = HealthcareFacility(
                facility_code=f"FAC-BM-{idx:02d}",
                name=f"Benchmark Clinic {idx} [SYNTHETIC]",
                facility_type="PHC",
                district="Benchmark District",
                region_zone="Zone A",
                address_summary="Synthetic Address",
                latitude=12.95,
                longitude=77.59,
                cold_chain_capable=True,
                storage_capacity_units=5000,
                is_synthetic_demo=True,
                is_active=True,
            )
            dst_fac = HealthcareFacility(
                facility_code=f"SRC-BM-{idx:02d}",
                name=f"Benchmark Donor {idx} [SYNTHETIC]",
                facility_type="WAREHOUSE",
                district="Benchmark District",
                region_zone="Zone A",
                address_summary="Synthetic Hub",
                latitude=12.97,
                longitude=77.60,
                cold_chain_capable=True,
                storage_capacity_units=10000,
                is_synthetic_demo=True,
                is_active=True,
            )
            med = Medicine(
                medicine_code=f"MED-BM-{idx:02d}",
                name=f"Benchmark Medicine {idx}",
                generic_name="Generic",
                category="Essential",
                dosage_form="Tablet",
                unit="units",
                storage_requirement="AMBIENT",
                unit_cost_inr=10.0,
                is_essential=True,
                min_shelf_life_days_for_transfer=30,
            )
            db.add_all([sup, fac, dst_fac, med])
            db.flush()

            valid_batch = MedicineBatch(
                medicine_id=med.id,
                supplier_id=sup.id,
                batch_number=f"B-BM-VALID-{idx}",
                manufacturing_date=PREDICTION_DATE - timedelta(days=90),
                expiry_date=PREDICTION_DATE + timedelta(days=240),
                is_valid=True,
            )
            db.add(valid_batch)
            db.flush()

            db.add(
                InventoryRecord(
                    facility_id=fac.id,
                    medicine_id=med.id,
                    batch_id=valid_batch.id,
                    quantity_on_hand=spec.initial_confirmed_stock,
                    reserved_quantity=0,
                    quarantined_quantity=0,
                    safety_stock_level=spec.safety_stock_level,
                    last_verified_at=PREDICTION_DT - timedelta(days=1),
                    verification_status="VERIFIED",
                    is_transferable_confirmed=True,
                )
            )
            if spec.excluded_unverified_stock > 0:
                quar_batch = MedicineBatch(
                    medicine_id=med.id,
                    supplier_id=sup.id,
                    batch_number=f"B-BM-QUAR-{idx}",
                    manufacturing_date=PREDICTION_DATE - timedelta(days=90),
                    expiry_date=PREDICTION_DATE + timedelta(days=240),
                    is_valid=True,
                )
                db.add(quar_batch)
                db.flush()
                db.add(
                    InventoryRecord(
                        facility_id=fac.id,
                        medicine_id=med.id,
                        batch_id=quar_batch.id,
                        quantity_on_hand=spec.excluded_unverified_stock,
                        reserved_quantity=0,
                        quarantined_quantity=spec.excluded_unverified_stock,
                        safety_stock_level=0,
                        last_verified_at=PREDICTION_DT - timedelta(days=1),
                        verification_status="QUARANTINED",
                        is_transferable_confirmed=False,
                    )
                )

            # History ONLY strictly up to PREDICTION_DATE (no future leakage)
            for days_ago, qty in spec.history_series_past_30d:
                db.add(
                    ConsumptionHistory(
                        facility_id=fac.id,
                        medicine_id=med.id,
                        usage_date=PREDICTION_DATE - timedelta(days=days_ago),
                        quantity_consumed=qty,
                        is_synthetic_demo=True,
                    )
                )

            # Scheduled incoming known at PREDICTION_DATE
            for o_idx, (exp_offset, o_qty, kind) in enumerate(spec.scheduled_incoming_known_at_t0, start=1):
                if kind == "PO":
                    db.add(
                        ProcurementOrder(
                            order_code=f"PO-BM-{idx}-{o_idx}",
                            facility_id=fac.id,
                            medicine_id=med.id,
                            supplier_id=sup.id,
                            quantity_ordered=o_qty,
                            estimated_cost_inr=o_qty * 10.0,
                            expected_delivery_at=PREDICTION_DT + timedelta(days=exp_offset),
                            status="ORDERED",
                        )
                    )
                else:
                    db.add(
                        TransferRequest(
                            request_code=f"TR-BM-{idx}-{o_idx}",
                            source_facility_id=dst_fac.id,
                            destination_facility_id=fac.id,
                            medicine_id=med.id,
                            batch_id=valid_batch.id,
                            quantity_requested=o_qty,
                            urgency="HIGH",
                            status="APPROVED",
                            estimated_travel_minutes=45 if exp_offset == 0 else 600,
                        )
                    )
            db.flush()

            pred = predict_facility_medicine_stockout(
                db, facility=fac, medicine=med, reference_now=PREDICTION_DT
            )
            db.rollback()

        actual_days, actual_unmet, actual_urgent = simulate_ground_truth_ledger(spec)
        pred_days = pred["estimated_days_until_stockout"]
        pred_alert = pred["risk_category"] in ("CRITICAL", "HIGH")

        abs_err = round(abs(pred_days - actual_days), 2) if (pred_days is not None and actual_days is not None) else None
        sq_err = round((pred_days - actual_days) ** 2, 4) if abs_err is not None else None

        results.append(
            {
                "scenario_id": spec.scenario_id,
                "category": spec.category,
                "initial_confirmed": spec.initial_confirmed_stock,
                "excluded_unverified": spec.excluded_unverified_stock,
                "configured_lead_days": spec.configured_lead_time_days,
                "actual_lead_days": spec.actual_lead_time_days,
                "pred_confirmed": pred["confirmed_available_quantity"],
                "pred_avg_daily": pred["avg_daily_consumption"],
                "pred_std_dev": pred["demand_std_dev"],
                "pred_reorder_point": pred["reorder_point"],
                "pred_risk": pred["risk_category"],
                "pred_days_until_stockout": pred_days if pred_days is not None else "UNAVAILABLE",
                "actual_days_until_stockout": actual_days if actual_days is not None else f">{HORIZON_DAYS}",
                "abs_error_days": abs_err if abs_err is not None else "N/A",
                "squared_error": sq_err if sq_err is not None else "N/A",
                "actual_unmet_units_60d": actual_unmet,
                "pred_alert_urgent": pred_alert,
                "actual_urgent_event": actual_urgent,
                "classification_outcome": (
                    "TP" if pred_alert and actual_urgent else
                    "FP" if pred_alert and not actual_urgent else
                    "FN" if not pred_alert and actual_urgent else
                    "TN"
                ),
                "description": spec.description,
            }
        )

    engine.dispose()

    # Compute honest aggregate metrics over valid comparable scenarios
    comparable_errors = [r["abs_error_days"] for r in results if isinstance(r["abs_error_days"], (int, float))]
    comparable_sq = [r["squared_error"] for r in results if isinstance(r["squared_error"], (int, float))]
    mae = round(sum(comparable_errors) / len(comparable_errors), 2) if comparable_errors else 0.0
    rmse = round(math.sqrt(sum(comparable_sq) / len(comparable_sq)), 2) if comparable_sq else 0.0

    tp = sum(1 for r in results if r["classification_outcome"] == "TP")
    fp = sum(1 for r in results if r["classification_outcome"] == "FP")
    fn = sum(1 for r in results if r["classification_outcome"] == "FN")
    tn = sum(1 for r in results if r["classification_outcome"] == "TN")
    precision = round(tp / (tp + fp), 3) if (tp + fp) > 0 else 0.0
    recall = round(tp / (tp + fn), 3) if (tp + fn) > 0 else 0.0
    f1 = round((2 * precision * recall) / (precision + recall), 3) if (precision + recall) > 0 else 0.0

    csv_path = out_dir / "stockout_metrics.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(results[0].keys()))
        writer.writeheader()
        writer.writerows(results)

    defs_path = out_dir / "scenario_definitions.json"
    defs_payload = {
        "generated_for": "MEDGUARD Milestone 4 Stockout Prediction Benchmark (100% synthetic data)",
        "prediction_reference_date": str(PREDICTION_DATE),
        "horizon_days": HORIZON_DAYS,
        "summary_metrics": {
            "total_scenarios": len(results),
            "comparable_stockout_time_scenarios": len(comparable_errors),
            "mae_days": mae,
            "rmse_days": rmse,
            "alert_tp": tp,
            "alert_fp": fp,
            "alert_fn": fn,
            "alert_tn": tn,
            "alert_precision": precision,
            "alert_recall": recall,
            "alert_f1": f1,
            "probability_calibration_note": "Engine outputs deterministic day/risk categories, not calibrated probabilities.",
        },
        "scenarios": [asdict(s) for s in scenarios],
    }
    defs_path.write_text(json.dumps(defs_payload, indent=2), encoding="utf-8")
    return {"summary": defs_payload["summary_metrics"], "rows": results}


if __name__ == "__main__":
    bm_dir = Path(__file__).resolve().parents[1]
    res = run_benchmark(bm_dir)
    print(json.dumps(res["summary"], indent=2))
