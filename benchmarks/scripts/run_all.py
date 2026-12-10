"""Reproducible Master Benchmark Runner for MEDGUARD Milestone 4."""

import json
from pathlib import Path
import sys

SCRIPTS_DIR = Path(__file__).resolve().parent
BM_DIR = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import benchmark_performance
import benchmark_redistribution_and_truth
import benchmark_simulations
import benchmark_stockout
import generate_charts


def main() -> None:
    print("1/5 Running Stockout Prediction Validation...")
    s_res = benchmark_stockout.run_benchmark(BM_DIR)

    print("2/5 Running Truth Engine & Redistribution Safety Benchmarks...")
    r_res = benchmark_redistribution_and_truth.run_benchmark(BM_DIR)

    print("3/5 Running Counterfactual & Digital Twin Benchmarks...")
    sim_res = benchmark_simulations.run_benchmark(BM_DIR)

    print("4/5 Running Scale & Performance Benchmarks (5 -> 500 facilities)...")
    p_res = benchmark_performance.run_benchmark(BM_DIR)

    print("5/5 Generating Benchmark Charts...")
    charts = generate_charts.generate_all(BM_DIR)

    summary = {
        "stockout_summary": s_res["summary"],
        "truth_and_redistribution_passed": f"{sum(1 for x in r_res if x['passed'])}/{len(r_res)}",
        "simulation_rows": len(sim_res["rows"]),
        "performance_rows": len(p_res),
        "charts": charts,
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
