"""Master Benchmark Runner for MEDGUARD Milestone 4.1 (Decision Intelligence Correction)."""

import json
from pathlib import Path
import sys

SCRIPTS_DIR = Path(__file__).resolve().parent
BM41_DIR = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import evaluate_m41_counterfactuals
import evaluate_m41_stockout
import generate_m41_charts


def main() -> None:
    print("1/3 Running 3-Split Stockout Evaluation (DEV, CALIBRATION, UNTOUCHED FINAL_TEST)...")
    s_res = evaluate_m41_stockout.run_evaluation(BM41_DIR)

    print("2/3 Running Counterfactual Decision Model & Sensitivity Analysis...")
    c_res = evaluate_m41_counterfactuals.run_benchmark(BM41_DIR)

    print("3/3 Generating Milestone 4.1 SVG Charts...")
    charts = generate_m41_charts.generate_all(BM41_DIR)

    print(
        json.dumps(
            {
                "split_summary": s_res["summary_rows"][:6],
                "counterfactual_rows": len(c_res["comparisons"]),
                "sensitivity_rows": len(c_res["sensitivity"]),
                "charts": charts,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
