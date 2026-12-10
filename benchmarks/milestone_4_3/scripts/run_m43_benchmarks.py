"""Run complete Milestone 4.3 Robustness, Factorial, Ablation, Metamorphic & Stress Suite."""

import json
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parents[3]
BACKEND_DIR = ROOT_DIR / "backend"
M43_DIR = Path(__file__).resolve().parents[1]
M43_SCRIPTS = Path(__file__).resolve().parent

for p in (BACKEND_DIR, M43_SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.core.database import build_engine  # noqa: E402
from app.models import Base  # noqa: E402
from evaluate_m43_factorial_ablation import run_factorial_and_ablation  # noqa: E402
from evaluate_m43_stress_metamorphic_cf import (  # noqa: E402
    run_counterfactual_stress_suite,
    run_metamorphic_suite,
    run_stress_suite,
)
from generate_m43_charts import generate_all_charts  # noqa: E402
from scenarios_m43 import save_scenario_catalog  # noqa: E402


def main() -> None:
    M43_DIR.mkdir(parents=True, exist_ok=True)
    save_scenario_catalog(M43_DIR)

    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, class_=Session)

    fa_res = run_factorial_and_ablation(M43_DIR)
    st_res = run_stress_suite(M43_DIR, SessionLocal)
    mm_res = run_metamorphic_suite(M43_DIR, SessionLocal)
    cf_res = run_counterfactual_stress_suite(M43_DIR, SessionLocal)
    charts = generate_all_charts(M43_DIR)

    print("=== MILESTONE 4.3 BENCHMARK SUMMARY ===")
    print("Factorial runs:", fa_res["factorial_count"])
    print("Canonical PO cells (FACTORIAL_UNTOUCHED):")
    for row in fa_res["cell_summary"]:
        if row["group_type"] in {"overall", "canonical_po_cell"}:
            print(" ", row)
    print("Ablations:")
    for row in fa_res["ablation_rows"]:
        print(" ", row)
    print("Unseen Stress Summary (N=39):", st_res["summary"])
    print("Metamorphic Invariants:", {"total": mm_res["total"], "passed": mm_res["passed"], "failed": mm_res["failed"]})
    print("Counterfactual Stress Rows:", len(cf_res))
    print("Charts generated:", charts)


if __name__ == "__main__":
    main()
