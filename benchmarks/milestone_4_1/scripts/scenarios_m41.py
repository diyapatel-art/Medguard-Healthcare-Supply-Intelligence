"""Three-split deterministic synthetic stockout scenarios for Milestone 4.1.

Splits:
- DEV (24 scenarios): Diagnostic set covering all 10 failure & demand patterns.
- CALIBRATION (30 scenarios): Threshold selection set for buffer/recency/alert rules.
- FINAL_TEST (40 scenarios): Untouched held-out evaluation set with independent seeds.

All scenarios use 100% synthetic demand and ledger rules with ZERO future leakage at t0.
"""

from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
import math
import random

PREDICTION_DATE = date(2026, 7, 1)
PREDICTION_DT = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
HORIZON_DAYS = 60


@dataclass
class M41ScenarioSpec:
    split: str  # DEV | CALIBRATION | FINAL_TEST
    scenario_id: str
    category: str
    description: str
    initial_confirmed_stock: int
    excluded_unverified_stock: int
    safety_stock_level: int
    configured_lead_time_days: int
    actual_lead_time_days: int
    supplier_reliability_score: float
    history_series_past_30d: list[tuple[int, int]]  # (days_before_t0, qty) strictly <= t0
    future_daily_demand_60d: list[int]  # ground-truth demand for day 0..59 (NEVER given to model)
    scheduled_incoming_known_at_t0: list[tuple[int, int, str]]  # (expected_day_offset, qty, kind)
    actual_incoming_arrivals: list[tuple[int, int]]  # ground-truth arrivals
    unexpected_shrinkage_after_t0: list[tuple[int, int]]  # ground-truth unexpected losses


def simulate_ground_truth(spec: M41ScenarioSpec) -> tuple[float | None, int, bool]:
    """Independent ground-truth ledger simulation from t0 forward."""
    arr_map: dict[int, int] = {}
    for d, q in spec.actual_incoming_arrivals:
        arr_map[d] = arr_map.get(d, 0) + q
    shr_map: dict[int, int] = {}
    for d, q in spec.unexpected_shrinkage_after_t0:
        shr_map[d] = shr_map.get(d, 0) + q

    stock = float(spec.initial_confirmed_stock)
    stockout_day: float | None = None
    unmet_units = 0

    for day in range(HORIZON_DAYS):
        stock += float(arr_map.get(day, 0))
        stock = max(0.0, stock - float(shr_map.get(day, 0)))
        demand = float(spec.future_daily_demand_60d[day])
        if demand <= 0:
            continue
        if stock <= 0.0:
            if stockout_day is None:
                stockout_day = float(day)
            unmet_units += int(demand)
        elif stock < demand:
            if stockout_day is None:
                stockout_day = round(day + (stock / demand), 1)
            unmet_units += int(math.ceil(demand - stock))
            stock = 0.0
        else:
            stock -= demand

    # Urgent stockout benchmark target: stockout occurs within (configured_lead_time + 3) days
    urgent_cutoff = float(spec.configured_lead_time_days + 3)
    actually_urgent = stockout_day is not None and stockout_day <= urgent_cutoff
    return stockout_day, unmet_units, actually_urgent


def _gen_seeded_scenarios(split_name: str, base_seed: int, counts_per_cat: dict[str, int]) -> list[M41ScenarioSpec]:
    """Generate parameterized synthetic ledgers across 10 scenario categories."""
    out: list[M41ScenarioSpec] = []
    rng = random.Random(base_seed)

    def _next_idx(cat: str, k: int) -> str:
        return f"{split_name[:3]}_{cat.split('_', 1)[0]}_{k + 1:02d}"

    # 1. Stable demand
    for k in range(counts_per_cat["1_stable_demand"]):
        rate = rng.randint(10, 32)
        lt = rng.randint(3, 6)
        is_urgent = (k % 2 == 0)
        days_cov = rng.uniform(2.0, lt + 2.2) if is_urgent else rng.uniform(lt + 6.0, 28.0)
        init_qty = int(round(rate * days_cov))
        out.append(
            M41ScenarioSpec(
                split=split_name,
                scenario_id=_next_idx("1_stable_demand", k),
                category="1_stable_demand",
                description=f"Steady {rate}/d demand, {init_qty} units confirmed, lead={lt}d.",
                initial_confirmed_stock=init_qty,
                excluded_unverified_stock=0,
                safety_stock_level=rate * 2,
                configured_lead_time_days=lt,
                actual_lead_time_days=lt,
                supplier_reliability_score=0.95,
                history_series_past_30d=[(d, rate) for d in range(1, 31)],
                future_daily_demand_60d=[rate] * 60,
                scheduled_incoming_known_at_t0=[],
                actual_incoming_arrivals=[],
                unexpected_shrinkage_after_t0=[],
            )
        )

    # 2. Intermittent demand (half logged-zeros, half missing-zero-rows!)
    for k in range(counts_per_cat["2_intermittent_demand"]):
        period = rng.randint(4, 6)
        burst = rng.randint(18, 42)
        lt = rng.randint(4, 6)
        eff_rate = burst / period
        is_urgent = (k % 3 == 0)
        init_qty = int(round(eff_rate * (lt + 0.5 if is_urgent else rng.uniform(12.0, 26.0))))
        hist_full = [(d, burst if d % period == 0 else 0) for d in range(1, 31)]
        fut = [burst if (d + 1) % period == 0 else 0 for d in range(60)]
        omit_zeros = (k % 2 == 1)
        hist = [(d, q) for d, q in hist_full if q > 0] if omit_zeros else hist_full
        out.append(
            M41ScenarioSpec(
                split=split_name,
                scenario_id=_next_idx("2_intermittent_demand", k),
                category="2_intermittent_demand",
                description=f"Intermittent {burst}u every {period}d ({'missing 0-rows' if omit_zeros else 'with 0-rows'}).",
                initial_confirmed_stock=init_qty,
                excluded_unverified_stock=0,
                safety_stock_level=int(round(eff_rate * 2)),
                configured_lead_time_days=lt,
                actual_lead_time_days=lt,
                supplier_reliability_score=0.92,
                history_series_past_30d=hist,
                future_daily_demand_60d=fut,
                scheduled_incoming_known_at_t0=[],
                actual_incoming_arrivals=[],
                unexpected_shrinkage_after_t0=[],
            )
        )

    # 3. Sudden demand spikes (half pre-t0 recent ramp, half post-t0 shock)
    for k in range(counts_per_cat["3_sudden_spike"]):
        base_r = rng.randint(8, 16)
        spike_r = base_r * rng.randint(2, 3)
        lt = rng.randint(4, 6)
        ramp_pre_t0 = (k % 2 == 0)
        if ramp_pre_t0:
            ramp_days = rng.randint(4, 7)
            hist = [(d, spike_r if d <= ramp_days else base_r) for d in range(1, 31)]
            init_qty = int(round(spike_r * rng.uniform(3.5, lt + 2.0)))
        else:
            hist = [(d, base_r) for d in range(1, 31)]
            init_qty = int(round(spike_r * rng.uniform(4.0, 9.0)))
        out.append(
            M41ScenarioSpec(
                split=split_name,
                scenario_id=_next_idx("3_sudden_spike", k),
                category="3_sudden_spike",
                description=f"{'Recent pre-t0 ramp' if ramp_pre_t0 else 'Unannounced post-t0 spike'} {base_r}->{spike_r}/d.",
                initial_confirmed_stock=init_qty,
                excluded_unverified_stock=0,
                safety_stock_level=base_r * 3,
                configured_lead_time_days=lt,
                actual_lead_time_days=lt,
                supplier_reliability_score=0.93,
                history_series_past_30d=hist,
                future_daily_demand_60d=[spike_r] * 60,
                scheduled_incoming_known_at_t0=[],
                actual_incoming_arrivals=[],
                unexpected_shrinkage_after_t0=[],
            )
        )

    # 4. Seasonal cyclical wave
    for k in range(counts_per_cat["4_seasonal_demand"]):
        mid = rng.randint(14, 24)
        amp = rng.randint(6, 12)
        phase = rng.uniform(0.0, math.pi)
        lt = rng.randint(4, 6)
        hist = [(d, max(2, int(round(mid + amp * math.sin(phase + (30 - d) * 2 * math.pi / 14))))) for d in range(1, 31)]
        fut = [max(2, int(round(mid + amp * math.sin(phase + (30 + d) * 2 * math.pi / 14)))) for d in range(60)]
        days_cov = rng.uniform(3.5, lt + 1.5) if k % 2 == 0 else rng.uniform(12.0, 24.0)
        init_qty = int(round(mid * days_cov))
        out.append(
            M41ScenarioSpec(
                split=split_name,
                scenario_id=_next_idx("4_seasonal_demand", k),
                category="4_seasonal_demand",
                description=f"Bi-weekly cyclical wave mid={mid}/d amp={amp}, init={init_qty}.",
                initial_confirmed_stock=init_qty,
                excluded_unverified_stock=0,
                safety_stock_level=mid * 2,
                configured_lead_time_days=lt,
                actual_lead_time_days=lt,
                supplier_reliability_score=0.94,
                history_series_past_30d=hist,
                future_daily_demand_60d=fut,
                scheduled_incoming_known_at_t0=[],
                actual_incoming_arrivals=[],
                unexpected_shrinkage_after_t0=[],
            )
        )

    # 5. Supplier delays
    for k in range(counts_per_cat["5_supplier_delay"]):
        rate = rng.randint(14, 24)
        lt = rng.randint(3, 5)
        exp_po = rng.randint(2, lt)
        delay_days = rng.randint(3, 7)
        rel = round(rng.uniform(0.68, 0.84), 2)
        is_exposed = (k % 2 == 0)
        init_qty = rate * (exp_po + 1) if is_exposed else rate * (exp_po + delay_days + 3)
        po_qty = rate * 10
        out.append(
            M41ScenarioSpec(
                split=split_name,
                scenario_id=_next_idx("5_supplier_delay", k),
                category="5_supplier_delay",
                description=f"PO +{po_qty} expected d{exp_po} delayed +{delay_days}d (rel={rel}).",
                initial_confirmed_stock=init_qty,
                excluded_unverified_stock=0,
                safety_stock_level=rate * 2,
                configured_lead_time_days=lt,
                actual_lead_time_days=lt + delay_days,
                supplier_reliability_score=rel,
                history_series_past_30d=[(d, rate) for d in range(1, 31)],
                future_daily_demand_60d=[rate] * 60,
                scheduled_incoming_known_at_t0=[(exp_po, po_qty, "PO")],
                actual_incoming_arrivals=[(exp_po + delay_days, po_qty)],
                unexpected_shrinkage_after_t0=[],
            )
        )

    # 6. Variable supplier lead times & demand jitter
    for k in range(counts_per_cat["6_variable_lead_time"]):
        base_r = rng.randint(12, 22)
        lt = rng.randint(3, 5)
        rel = round(rng.uniform(0.75, 0.90), 2)
        hist = [(d, max(2, base_r + rng.randint(-6, 6))) for d in range(1, 31)]
        fut = [max(2, base_r + rng.randint(-6, 6)) for _ in range(60)]
        init_qty = int(round(base_r * rng.uniform(4.5, 16.0)))
        out.append(
            M41ScenarioSpec(
                split=split_name,
                scenario_id=_next_idx("6_variable_lead_time", k),
                category="6_variable_lead_time",
                description=f"Noisy demand ~{base_r}/d with supplier reliability={rel}.",
                initial_confirmed_stock=init_qty,
                excluded_unverified_stock=0,
                safety_stock_level=base_r * 2,
                configured_lead_time_days=lt,
                actual_lead_time_days=lt + rng.randint(1, 4),
                supplier_reliability_score=rel,
                history_series_past_30d=hist,
                future_daily_demand_60d=fut,
                scheduled_incoming_known_at_t0=[],
                actual_incoming_arrivals=[],
                unexpected_shrinkage_after_t0=[],
            )
        )

    # 7. Unexpected inventory reductions (quarantined excluded at t0 + unexpected breakage)
    for k in range(counts_per_cat["7_unexpected_reduction"]):
        rate = rng.randint(12, 22)
        lt = rng.randint(4, 5)
        excl = rng.randint(120, 600)
        init_qty = int(round(rate * rng.uniform(1.5, 9.0)))
        breakage = rng.randint(20, 50) if k % 2 == 0 else 0
        out.append(
            M41ScenarioSpec(
                split=split_name,
                scenario_id=_next_idx("7_unexpected_reduction", k),
                category="7_unexpected_reduction",
                description=f"Excluded {excl} unverified at t0; confirmed={init_qty}; breakage={breakage}.",
                initial_confirmed_stock=init_qty,
                excluded_unverified_stock=excl,
                safety_stock_level=rate * 2,
                configured_lead_time_days=lt,
                actual_lead_time_days=lt,
                supplier_reliability_score=0.92,
                history_series_past_30d=[(d, rate) for d in range(1, 31)],
                future_daily_demand_60d=[rate] * 60,
                scheduled_incoming_known_at_t0=[],
                actual_incoming_arrivals=[],
                unexpected_shrinkage_after_t0=[(1, breakage)] if breakage > 0 else [],
            )
        )

    # 8. Incoming procurement & transfers (arriving on schedule)
    for k in range(counts_per_cat["8_incoming_orders"]):
        rate = rng.randint(14, 22)
        lt = 4
        has_gap = (k % 2 == 1)
        init_qty = rate * 1 if has_gap else rate * 3
        sched = [(3, rate * 10, "PO")] if has_gap else [(0, rate * 4, "TRANSFER"), (3, rate * 10, "PO")]
        out.append(
            M41ScenarioSpec(
                split=split_name,
                scenario_id=_next_idx("8_incoming_orders", k),
                category="8_incoming_orders",
                description=f"Scheduled orders ({'mid-gap stockout' if has_gap else 'bridge+PO covered'}).",
                initial_confirmed_stock=init_qty,
                excluded_unverified_stock=0,
                safety_stock_level=rate * 2,
                configured_lead_time_days=lt,
                actual_lead_time_days=lt,
                supplier_reliability_score=0.95,
                history_series_past_30d=[(d, rate) for d in range(1, 31)],
                future_daily_demand_60d=[rate] * 60,
                scheduled_incoming_known_at_t0=sched,
                actual_incoming_arrivals=[(d, q) for d, q, _ in sched],
                unexpected_shrinkage_after_t0=[],
            )
        )

    # 9. Low-stock and zero-stock conditions
    for k in range(counts_per_cat["9_low_and_zero_stock"]):
        rate = rng.randint(10, 24)
        lt = rng.randint(4, 6)
        init_qty = 0 if k % 2 == 0 else int(round(rate * rng.uniform(0.8, 2.8)))
        out.append(
            M41ScenarioSpec(
                split=split_name,
                scenario_id=_next_idx("9_low_and_zero_stock", k),
                category="9_low_and_zero_stock",
                description=f"Zero/near-zero stock ({init_qty}u at {rate}/d).",
                initial_confirmed_stock=init_qty,
                excluded_unverified_stock=0,
                safety_stock_level=rate * 2,
                configured_lead_time_days=lt,
                actual_lead_time_days=lt,
                supplier_reliability_score=0.94,
                history_series_past_30d=[(d, rate) for d in range(1, 31)],
                future_daily_demand_60d=[rate] * 60,
                scheduled_incoming_known_at_t0=[],
                actual_incoming_arrivals=[],
                unexpected_shrinkage_after_t0=[],
            )
        )

    # 10. Insufficient / zero history
    for k in range(counts_per_cat["10_insufficient_history"]):
        true_rate = rng.randint(8, 18)
        lt = 4
        zero_hist = (k % 2 == 0)
        hist = [] if zero_hist else [(1, max(2, true_rate - 3)), (2, true_rate + 4)]
        init_qty = rng.choice([0, true_rate * 4, true_rate * 15]) if zero_hist else true_rate * 10
        out.append(
            M41ScenarioSpec(
                split=split_name,
                scenario_id=_next_idx("10_insufficient_history", k),
                category="10_insufficient_history",
                description=f"{'0 history days' if zero_hist else '2 noisy days'}, init={init_qty}u, hidden true={true_rate}/d.",
                initial_confirmed_stock=init_qty,
                excluded_unverified_stock=0,
                safety_stock_level=true_rate * 2,
                configured_lead_time_days=lt,
                actual_lead_time_days=lt,
                supplier_reliability_score=0.92,
                history_series_past_30d=hist,
                future_daily_demand_60d=[true_rate] * 60,
                scheduled_incoming_known_at_t0=[],
                actual_incoming_arrivals=[],
                unexpected_shrinkage_after_t0=[],
            )
        )

    return out


def build_all_splits() -> dict[str, list[M41ScenarioSpec]]:
    dev_counts = {
        "1_stable_demand": 3,
        "2_intermittent_demand": 3,
        "3_sudden_spike": 3,
        "4_seasonal_demand": 2,
        "5_supplier_delay": 3,
        "6_variable_lead_time": 2,
        "7_unexpected_reduction": 2,
        "8_incoming_orders": 2,
        "9_low_and_zero_stock": 2,
        "10_insufficient_history": 2,
    }  # 24 scenarios
    cal_counts = {k: 3 for k in dev_counts}  # 30 scenarios
    test_counts = {k: 4 for k in dev_counts}  # 40 untouched held-out scenarios
    return {
        "DEV": _gen_seeded_scenarios("DEV", 101, dev_counts),
        "CALIBRATION": _gen_seeded_scenarios("CALIBRATION", 202, cal_counts),
        "FINAL_TEST": _gen_seeded_scenarios("FINAL_TEST", 404, test_counts),
    }
