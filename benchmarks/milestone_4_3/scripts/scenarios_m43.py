"""Milestone 4.3 Scenario Generators (Multiple Seeds, Zero Future Leakage).

1. Balanced Factorial Grid (breaking M4.1 supplier-reliability / delay confounding):
   - supplier_reliability: high (0.96), medium (0.85), low (0.65)
   - actual_delay_days: none (0), moderate (+3), severe (+7)
   - demand_pattern: stable, intermittent, rising, volatile
   - reporting_regime: complete, delayed, missing
   - incoming_orders: none, scheduled_ontime, delayed, partially_fulfilled
   Generated across 2 independent seeds:
   - Seed 4301 -> FACTORIAL_AUDIT (exploration)
   - Seed 4302 -> FACTORIAL_UNTOUCHED (held-out evaluation)

2. Unseen Robustness Stress Suite (Seeds 4311, 4312, 4313):
   - Extreme demand volatility, abrupt demand reduction, repeated spikes,
     supplier cancellation, partial procurement, simultaneous outage + spike,
     lying reliability metadata, stale verification, conflicting transactions,
     coupled multi-facility shortages, and exact alert-threshold boundaries.
"""

from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
import json
from pathlib import Path
import random
import sys

ROOT_DIR = Path(__file__).resolve().parents[3]
M41_SCRIPTS = ROOT_DIR / "benchmarks" / "milestone_4_1" / "scripts"
if str(M41_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(M41_SCRIPTS))

from scenarios_m41 import (  # noqa: E402
    HORIZON_DAYS,
    M41ScenarioSpec,
    PREDICTION_DATE,
    PREDICTION_DT,
    simulate_ground_truth,
)

FACTORIAL_SEEDS = {
    "FACTORIAL_AUDIT": 4301,
    "FACTORIAL_UNTOUCHED": 4302,
}
STRESS_SEEDS = [4311, 4312, 4313]


@dataclass(frozen=True)
class M43FactorialSpec:
    split: str
    seed: int
    scenario_id: str
    supplier_reliability_tier: str  # high | medium | low
    supplier_reliability_score: float
    actual_delay_tier: str  # none | moderate | severe
    actual_delay_days: int
    demand_pattern: str  # stable | intermittent | rising | volatile
    reporting_regime: str  # complete | delayed | missing
    incoming_order_type: str  # none | scheduled | delayed | partially_fulfilled
    verification_age_days: int
    excluded_unverified_stock: int
    spec: M41ScenarioSpec


@dataclass(frozen=True)
class M43StressSpec:
    seed: int
    scenario_id: str
    stress_type: str
    description: str
    verification_age_days: int
    has_invalid_batch: bool
    spec: M41ScenarioSpec


def _build_demand_and_history(
    *,
    rng: random.Random,
    pattern: str,
    reporting: str,
) -> tuple[list[tuple[int, int]], list[int], float, int]:
    """Return (history_past_30d, future_60d, true_avg_rate, ver_age_days)."""
    base = rng.randint(15, 22)
    if pattern == "stable":
        full_hist = [(d, base) for d in range(1, 31)]
        fut = [base] * HORIZON_DAYS
        true_rate = float(base)
    elif pattern == "intermittent":
        period = 5
        burst = base * 3
        full_hist = [(d, burst if d % period == 0 else 0) for d in range(1, 31)]
        fut = [burst if (d + 1) % period == 0 else 0 for d in range(HORIZON_DAYS)]
        true_rate = burst / period
    elif pattern == "rising":
        spike = int(round(base * 2.0))
        full_hist = [(d, spike if d <= 6 else base) for d in range(1, 31)]
        fut = [spike] * HORIZON_DAYS
        true_rate = float(spike)
    else:  # volatile
        full_hist = [(d, max(2, int(round(base + rng.uniform(-0.7, 0.7) * base)))) for d in range(1, 31)]
        fut = [max(2, int(round(base + rng.uniform(-0.7, 0.7) * base))) for _ in range(HORIZON_DAYS)]
        true_rate = float(base)

    # Apply reporting completeness mechanism strictly on historical logs & verification age
    if reporting == "complete":
        hist = full_hist
        ver_age = 1
    elif reporting == "delayed":
        # Physical count lagged 8 days and last 4 days failed to sync; omit 0-rows if any
        hist = [(d, q) for d, q in full_hist if d >= 5 and q > 0]
        if not hist:
            hist = [(10, max(1, int(round(true_rate * 2))))]
        ver_age = 8
    else:  # missing telemetry outage for last 12 days without explicit zero rows
        hist = [(d, q) for d, q in full_hist if d >= 13 and q > 0]
        if not hist:
            hist = [(15, max(1, int(round(true_rate * 2))))]
        ver_age = 12

    return hist, fut, true_rate, ver_age


def build_factorial_scenarios() -> list[M43FactorialSpec]:
    rel_levels = [("high", 0.96), ("medium", 0.85), ("low", 0.65)]
    delay_levels = [("none", 0), ("moderate", 3), ("severe", 7)]
    demand_patterns = ["stable", "intermittent", "rising", "volatile"]
    reporting_regimes = ["complete", "delayed", "missing"]
    incoming_types = ["none", "scheduled", "delayed", "partially_fulfilled"]

    scenarios: list[M43FactorialSpec] = []
    for split_name, seed in FACTORIAL_SEEDS.items():
        rng = random.Random(seed)
        idx = 0
        for rel_tier, rel_score in rel_levels:
            for delay_tier, base_delay_days in delay_levels:
                for pat in demand_patterns:
                    for rep in reporting_regimes:
                        for inc_type in incoming_types:
                            idx += 1
                            lt = 4
                            hist, fut, true_rate, ver_age = _build_demand_and_history(
                                rng=rng, pattern=pat, reporting=rep
                            )
                            # Effective physical arrival delay ONLY acts on POs; decouple delay from reliability score!
                            po_qty = int(round(true_rate * 12))
                            exp_po_day = 2
                            if inc_type == "none":
                                sched = []
                                actual_arr = []
                                effective_delay = base_delay_days
                            elif inc_type == "scheduled":
                                # PO expected day 2; slips only if delay_tier != none!
                                sched = [(exp_po_day, po_qty, "PO")]
                                effective_delay = base_delay_days
                                actual_arr = [(exp_po_day + base_delay_days, po_qty)]
                            elif inc_type == "delayed":
                                # Always enforce at least +3d PO slip when tier is none so delay cell tests slippage
                                effective_delay = base_delay_days if base_delay_days > 0 else 4
                                sched = [(exp_po_day, po_qty, "PO")]
                                actual_arr = [(exp_po_day + effective_delay, po_qty)]
                            else:  # partially_fulfilled
                                sched = [(exp_po_day, po_qty, "PO")]
                                effective_delay = base_delay_days
                                actual_arr = [(exp_po_day + base_delay_days, max(1, int(round(po_qty * 0.35))))]

                            # Balance urgent vs buffered initial stock symmetrically across all 5 factorial axes
                            urgent_sample = (((idx - 1) // len(incoming_types) + (idx - 1)) % 2 == 0)
                            if inc_type == "none":
                                cover_days = rng.uniform(2.5, 6.0) if urgent_sample else rng.uniform(11.0, 20.0)
                            else:
                                # Bridgeable on time (exp_po_day=2 < 3.5d stock), yet stockout if delayed >=3d!
                                cover_days = rng.uniform(3.2, 4.5) if urgent_sample else rng.uniform(10.0, 18.0)
                            init_qty = max(0, int(round(true_rate * cover_days)))
                            safety_lvl = max(1, int(round(true_rate * 2)))

                            sid = f"{split_name[:4]}_{idx:03d}"
                            m41_spec = M41ScenarioSpec(
                                split=split_name,
                                scenario_id=sid,
                                category=f"rel={rel_tier}|delay={delay_tier}|dem={pat}|rep={rep}|inc={inc_type}",
                                description=(
                                    f"rel={rel_tier}({rel_score}), delay={delay_tier}(+{effective_delay}d), "
                                    f"dem={pat}, rep={rep}, inc={inc_type}"
                                ),
                                initial_confirmed_stock=init_qty,
                                excluded_unverified_stock=0,
                                safety_stock_level=safety_lvl,
                                configured_lead_time_days=lt,
                                actual_lead_time_days=lt + effective_delay,
                                supplier_reliability_score=rel_score,
                                history_series_past_30d=hist,
                                future_daily_demand_60d=fut,
                                scheduled_incoming_known_at_t0=sched,
                                actual_incoming_arrivals=actual_arr,
                                unexpected_shrinkage_after_t0=[],
                            )
                            scenarios.append(
                                M43FactorialSpec(
                                    split=split_name,
                                    seed=seed,
                                    scenario_id=sid,
                                    supplier_reliability_tier=rel_tier,
                                    supplier_reliability_score=rel_score,
                                    actual_delay_tier=delay_tier,
                                    actual_delay_days=effective_delay,
                                    demand_pattern=pat,
                                    reporting_regime=rep,
                                    incoming_order_type=inc_type,
                                    verification_age_days=ver_age,
                                    excluded_unverified_stock=0,
                                    spec=m41_spec,
                                )
                            )
    return scenarios


def build_unseen_stress_scenarios() -> list[M43StressSpec]:
    """Generate 39 unseen stress + boundary scenarios across 3 random seeds (zero overlap with M4.1)."""
    out: list[M43StressSpec] = []
    for seed in STRESS_SEEDS:
        rng = random.Random(seed)
        lt = 4

        # 1. Extreme demand volatility (CV > 0.90)
        hist_vol = [(d, rng.choice([2, 4, 6, 38, 44])) for d in range(1, 31)]
        fut_vol = [rng.choice([2, 4, 6, 38, 44]) for _ in range(HORIZON_DAYS)]
        avg_v = sum(q for _, q in hist_vol) / 30.0
        out.append(
            M43StressSpec(
                seed=seed,
                scenario_id=f"STR_{seed}_01_extreme_volatility",
                stress_type="extreme_demand_volatility",
                description="Bimodal high-CV demand switching between 2-6 and 38-44/day.",
                verification_age_days=1,
                has_invalid_batch=False,
                spec=M41ScenarioSpec(
                    split="STRESS_UNSEEN",
                    scenario_id=f"STR_{seed}_01_extreme_volatility",
                    category="extreme_demand_volatility",
                    description="High CV volatility",
                    initial_confirmed_stock=int(round(avg_v * 5.0)),
                    excluded_unverified_stock=0,
                    safety_stock_level=int(round(avg_v * 2)),
                    configured_lead_time_days=lt,
                    actual_lead_time_days=lt,
                    supplier_reliability_score=0.94,
                    history_series_past_30d=hist_vol,
                    future_daily_demand_60d=fut_vol,
                    scheduled_incoming_known_at_t0=[],
                    actual_incoming_arrivals=[],
                    unexpected_shrinkage_after_t0=[],
                ),
            )
        )

        # 2. Abrupt demand reduction (32/d -> 6/d last 7d and stays 6/d; non-urgent, checks FP)
        hist_drop = [(d, 6 if d <= 7 else 32) for d in range(1, 31)]
        out.append(
            M43StressSpec(
                seed=seed,
                scenario_id=f"STR_{seed}_02_abrupt_demand_drop",
                stress_type="abrupt_demand_reduction",
                description="Demand drops from 32/d to 6/d last 7 days; stock=90u lasts 15d (true non-urgent).",
                verification_age_days=1,
                has_invalid_batch=False,
                spec=M41ScenarioSpec(
                    split="STRESS_UNSEEN",
                    scenario_id=f"STR_{seed}_02_abrupt_demand_drop",
                    category="abrupt_demand_reduction",
                    description="Abrupt demand drop",
                    initial_confirmed_stock=90,
                    excluded_unverified_stock=0,
                    safety_stock_level=20,
                    configured_lead_time_days=lt,
                    actual_lead_time_days=lt,
                    supplier_reliability_score=0.95,
                    history_series_past_30d=hist_drop,
                    future_daily_demand_60d=[6] * HORIZON_DAYS,
                    scheduled_incoming_known_at_t0=[],
                    actual_incoming_arrivals=[],
                    unexpected_shrinkage_after_t0=[],
                ),
            )
        )

        # 3. Repeated sawtooth spikes
        hist_rep = [(d, 40 if d % 7 in (1, 2) else 10) for d in range(1, 31)]
        fut_rep = [40 if d % 7 in (0, 1) else 10 for d in range(HORIZON_DAYS)]
        out.append(
            M43StressSpec(
                seed=seed,
                scenario_id=f"STR_{seed}_03_repeated_spikes",
                stress_type="repeated_demand_spikes",
                description="Weekly 2-day surge (40/d) over 10/d base.",
                verification_age_days=1,
                has_invalid_batch=False,
                spec=M41ScenarioSpec(
                    split="STRESS_UNSEEN",
                    scenario_id=f"STR_{seed}_03_repeated_spikes",
                    category="repeated_demand_spikes",
                    description="Repeated weekly spikes",
                    initial_confirmed_stock=105,
                    excluded_unverified_stock=0,
                    safety_stock_level=30,
                    configured_lead_time_days=lt,
                    actual_lead_time_days=lt,
                    supplier_reliability_score=0.93,
                    history_series_past_30d=hist_rep,
                    future_daily_demand_60d=fut_rep,
                    scheduled_incoming_known_at_t0=[],
                    actual_incoming_arrivals=[],
                    unexpected_shrinkage_after_t0=[],
                ),
            )
        )

        # 4. Supplier cancellation (scheduled PO never arrives)
        rate = rng.randint(16, 24)
        out.append(
            M43StressSpec(
                seed=seed,
                scenario_id=f"STR_{seed}_04_supplier_cancellation",
                stress_type="supplier_cancellation",
                description="PO for 200u expected day 2 cancelled post-t0 despite reliability=0.95.",
                verification_age_days=1,
                has_invalid_batch=False,
                spec=M41ScenarioSpec(
                    split="STRESS_UNSEEN",
                    scenario_id=f"STR_{seed}_04_supplier_cancellation",
                    category="supplier_cancellation",
                    description="Supplier cancels confirmed PO",
                    initial_confirmed_stock=rate * 4,
                    excluded_unverified_stock=0,
                    safety_stock_level=rate * 2,
                    configured_lead_time_days=lt,
                    actual_lead_time_days=99,
                    supplier_reliability_score=0.95,
                    history_series_past_30d=[(d, rate) for d in range(1, 31)],
                    future_daily_demand_60d=[rate] * HORIZON_DAYS,
                    scheduled_incoming_known_at_t0=[(2, 200, "PO")],
                    actual_incoming_arrivals=[],
                    unexpected_shrinkage_after_t0=[],
                ),
            )
        )

        # 5. Partial procurement fulfillment (30% filled)
        out.append(
            M43StressSpec(
                seed=seed,
                scenario_id=f"STR_{seed}_05_partial_procurement",
                stress_type="partial_procurement_fulfillment",
                description="200u PO delivers only 60u on day 2 while demand is 20/d (runs out day 6.0).",
                verification_age_days=1,
                has_invalid_batch=False,
                spec=M41ScenarioSpec(
                    split="STRESS_UNSEEN",
                    scenario_id=f"STR_{seed}_05_partial_procurement",
                    category="partial_procurement_fulfillment",
                    description="Partial PO fulfillment",
                    initial_confirmed_stock=60,
                    excluded_unverified_stock=0,
                    safety_stock_level=40,
                    configured_lead_time_days=lt,
                    actual_lead_time_days=lt,
                    supplier_reliability_score=0.91,
                    history_series_past_30d=[(d, 20) for d in range(1, 31)],
                    future_daily_demand_60d=[20] * HORIZON_DAYS,
                    scheduled_incoming_known_at_t0=[(2, 200, "PO")],
                    actual_incoming_arrivals=[(2, 60)],
                    unexpected_shrinkage_after_t0=[],
                ),
            )
        )

        # 6. Simultaneous reporting outage + sudden spike
        out.append(
            M43StressSpec(
                seed=seed,
                scenario_id=f"STR_{seed}_06_outage_plus_spike",
                stress_type="simultaneous_outage_and_spike",
                description="11d reporting blackout after 20/d logs while unseen post-outage demand spiked to 35/d.",
                verification_age_days=11,
                has_invalid_batch=False,
                spec=M41ScenarioSpec(
                    split="STRESS_UNSEEN",
                    scenario_id=f"STR_{seed}_06_outage_plus_spike",
                    category="simultaneous_outage_and_spike",
                    description="Reporting outage + demand spike",
                    initial_confirmed_stock=140,
                    excluded_unverified_stock=0,
                    safety_stock_level=40,
                    configured_lead_time_days=lt,
                    actual_lead_time_days=lt,
                    supplier_reliability_score=0.94,
                    history_series_past_30d=[(d, 20) for d in range(12, 31)],
                    future_daily_demand_60d=[35] * HORIZON_DAYS,
                    scheduled_incoming_known_at_t0=[],
                    actual_incoming_arrivals=[],
                    unexpected_shrinkage_after_t0=[],
                ),
            )
        )

        # 7. Incorrect supplier reliability metadata (claims 0.98 reliable, slips +7d!)
        out.append(
            M43StressSpec(
                seed=seed,
                scenario_id=f"STR_{seed}_07_lying_reliability_meta",
                stress_type="incorrect_supplier_reliability",
                description="Supplier marked 0.98 reliable yet PO slips +7 days past expected day 2.",
                verification_age_days=1,
                has_invalid_batch=False,
                spec=M41ScenarioSpec(
                    split="STRESS_UNSEEN",
                    scenario_id=f"STR_{seed}_07_lying_reliability_meta",
                    category="incorrect_supplier_reliability",
                    description="Optimistic metadata vs delayed PO",
                    initial_confirmed_stock=100,
                    excluded_unverified_stock=0,
                    safety_stock_level=40,
                    configured_lead_time_days=lt,
                    actual_lead_time_days=11,
                    supplier_reliability_score=0.98,
                    history_series_past_30d=[(d, 20) for d in range(1, 31)],
                    future_daily_demand_60d=[20] * HORIZON_DAYS,
                    scheduled_incoming_known_at_t0=[(2, 200, "PO")],
                    actual_incoming_arrivals=[(9, 200)],
                    unexpected_shrinkage_after_t0=[],
                ),
            )
        )

        # 8. Stale inventory verification (>= 30d old -> Truth Engine zeroes confirmed stock -> 0.0d actual/confirmed crisis)
        out.append(
            M43StressSpec(
                seed=seed,
                scenario_id=f"STR_{seed}_08_stale_inventory_35d",
                stress_type="stale_inventory_verification",
                description="400u unverified for 35d -> Truth Engine excludes all 400u, confirmed available = 0.",
                verification_age_days=35,
                has_invalid_batch=False,
                spec=M41ScenarioSpec(
                    split="STRESS_UNSEEN",
                    scenario_id=f"STR_{seed}_08_stale_inventory_35d",
                    category="stale_inventory_verification",
                    description="35d stale record",
                    initial_confirmed_stock=0,
                    excluded_unverified_stock=400,
                    safety_stock_level=40,
                    configured_lead_time_days=lt,
                    actual_lead_time_days=lt,
                    supplier_reliability_score=0.95,
                    history_series_past_30d=[(d, 20) for d in range(1, 31)],
                    future_daily_demand_60d=[20] * HORIZON_DAYS,
                    scheduled_incoming_known_at_t0=[],
                    actual_incoming_arrivals=[],
                    unexpected_shrinkage_after_t0=[],
                ),
            )
        )

        # 9. Conflicting inventory records (60u valid + 500u invalid expiry-contradiction/quarantined)
        out.append(
            M43StressSpec(
                seed=seed,
                scenario_id=f"STR_{seed}_09_conflicting_batches",
                stress_type="conflicting_inventory_transactions",
                description="60u verified vs 500u invalid/quarantined batch conflict; 20/d demand -> 3.0d crisis.",
                verification_age_days=1,
                has_invalid_batch=True,
                spec=M41ScenarioSpec(
                    split="STRESS_UNSEEN",
                    scenario_id=f"STR_{seed}_09_conflicting_batches",
                    category="conflicting_inventory_transactions",
                    description="Conflicting valid + invalid batch",
                    initial_confirmed_stock=60,
                    excluded_unverified_stock=500,
                    safety_stock_level=40,
                    configured_lead_time_days=lt,
                    actual_lead_time_days=lt,
                    supplier_reliability_score=0.95,
                    history_series_past_30d=[(d, 20) for d in range(1, 31)],
                    future_daily_demand_60d=[20] * HORIZON_DAYS,
                    scheduled_incoming_known_at_t0=[],
                    actual_incoming_arrivals=[],
                    unexpected_shrinkage_after_t0=[],
                ),
            )
        )

        # 10. Boundary probe: right AT HIGH boundary (6.0d == lt+2.0 -> HIGH TP)
        out.append(
            M43StressSpec(
                seed=seed,
                scenario_id=f"STR_{seed}_10_boundary_high_6_0d",
                stress_type="boundary_threshold",
                description="Exact lt+2.0d boundary: 120u / 20d = 6.0d (should classify HIGH).",
                verification_age_days=1,
                has_invalid_batch=False,
                spec=M41ScenarioSpec(
                    split="STRESS_UNSEEN",
                    scenario_id=f"STR_{seed}_10_boundary_high_6_0d",
                    category="boundary_threshold",
                    description="Boundary 6.0d",
                    initial_confirmed_stock=120,
                    excluded_unverified_stock=0,
                    safety_stock_level=20,
                    configured_lead_time_days=4,
                    actual_lead_time_days=4,
                    supplier_reliability_score=0.95,
                    history_series_past_30d=[(d, 20) for d in range(1, 31)],
                    future_daily_demand_60d=[20] * HORIZON_DAYS,
                    scheduled_incoming_known_at_t0=[],
                    actual_incoming_arrivals=[],
                    unexpected_shrinkage_after_t0=[],
                ),
            )
        )

        # 11. Boundary probe: right JUST ABOVE HIGH boundary (6.5d vs urgent_cutoff 7.0d!)
        out.append(
            M43StressSpec(
                seed=seed,
                scenario_id=f"STR_{seed}_11_boundary_just_above_6_5d",
                stress_type="boundary_threshold",
                description="Just above lt+2.0d (6.5d vs lt+3=7.0d ground-truth cutoff) under CV=0 (<0.35).",
                verification_age_days=1,
                has_invalid_batch=False,
                spec=M41ScenarioSpec(
                    split="STRESS_UNSEEN",
                    scenario_id=f"STR_{seed}_11_boundary_just_above_6_5d",
                    category="boundary_threshold",
                    description="Boundary 6.5d (expected MODERATE gap)",
                    initial_confirmed_stock=130,
                    excluded_unverified_stock=0,
                    safety_stock_level=20,
                    configured_lead_time_days=4,
                    actual_lead_time_days=4,
                    supplier_reliability_score=0.95,
                    history_series_past_30d=[(d, 20) for d in range(1, 31)],
                    future_daily_demand_60d=[20] * HORIZON_DAYS,
                    scheduled_incoming_known_at_t0=[],
                    actual_incoming_arrivals=[],
                    unexpected_shrinkage_after_t0=[],
                ),
            )
        )

        # 12. Multiple simultaneous network shortages (clinic under regional spike + slow lead=8d)
        out.append(
            M43StressSpec(
                seed=seed,
                scenario_id=f"STR_{seed}_12_multi_shortage_slow_lead",
                stress_type="multiple_simultaneous_shortages",
                description="Regional shortage contention pushes lead time 4d -> 8d alongside 1.5x ramp.",
                verification_age_days=1,
                has_invalid_batch=False,
                spec=M41ScenarioSpec(
                    split="STRESS_UNSEEN",
                    scenario_id=f"STR_{seed}_12_multi_shortage_slow_lead",
                    category="multiple_simultaneous_shortages",
                    description="Slow lead + ramp",
                    initial_confirmed_stock=135,
                    excluded_unverified_stock=0,
                    safety_stock_level=30,
                    configured_lead_time_days=4,
                    actual_lead_time_days=8,
                    supplier_reliability_score=0.80,
                    history_series_past_30d=[(d, 24 if d <= 5 else 16) for d in range(1, 31)],
                    future_daily_demand_60d=[24] * HORIZON_DAYS,
                    scheduled_incoming_known_at_t0=[(4, 200, "PO")],
                    actual_incoming_arrivals=[(8, 200)],
                    unexpected_shrinkage_after_t0=[],
                ),
            )
        )

        # 13. Cold-start 2-day vs 3-day threshold boundary
        out.append(
            M43StressSpec(
                seed=seed,
                scenario_id=f"STR_{seed}_13_cold_start_2day_boundary",
                stress_type="boundary_threshold",
                description="Exactly 2 days observed (below MIN_RELIABLE_OBSERVED_DAYS=3) -> must expose INSUFFICIENT_DATA.",
                verification_age_days=1,
                has_invalid_batch=False,
                spec=M41ScenarioSpec(
                    split="STRESS_UNSEEN",
                    scenario_id=f"STR_{seed}_13_cold_start_2day_boundary",
                    category="boundary_threshold",
                    description="2-day history boundary",
                    initial_confirmed_stock=90,
                    excluded_unverified_stock=0,
                    safety_stock_level=20,
                    configured_lead_time_days=lt,
                    actual_lead_time_days=lt,
                    supplier_reliability_score=0.95,
                    history_series_past_30d=[(1, 20), (2, 20)],
                    future_daily_demand_60d=[20] * HORIZON_DAYS,
                    scheduled_incoming_known_at_t0=[],
                    actual_incoming_arrivals=[],
                    unexpected_shrinkage_after_t0=[],
                ),
            )
        )
    return out


def save_scenario_catalog(out_dir: Path) -> None:
    fact = build_factorial_scenarios()
    stress = build_unseen_stress_scenarios()
    payload = {
        "factorial_seeds": FACTORIAL_SEEDS,
        "stress_seeds": STRESS_SEEDS,
        "factorial_count": len(fact),
        "stress_count": len(stress),
        "factorial_sample": [asdict(f) for f in fact[:12]],
        "stress_all": [asdict(s) for s in stress],
    }
    with (out_dir / "scenario_definitions_m43.json").open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)
