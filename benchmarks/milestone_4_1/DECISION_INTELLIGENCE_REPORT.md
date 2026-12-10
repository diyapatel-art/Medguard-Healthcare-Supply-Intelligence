# MEDGUARD — Milestone 4.1 Decision Intelligence Correction Report

> **Synthetic Data & Validation Notice:** All facilities, suppliers, medicines, batches, consumption histories, courier zones, and ground-truth ledgers in this report are **100% synthetic demonstration data**. No real hospital, pharmacy, supplier, or clinical system is connected or claimed.

---

## 1. Executive Summary

Milestone 4.1 corrected two core decision-intelligence weaknesses surfaced during Milestone 4 validation:
1. **Stockout Intelligence (`backend/app/services/stockout_service.py`):** Fixed zero-row omission errors, slow reaction to pre-$t_0$ consumption surges, overly tight lead-time alert boundaries, unflagged unreliable incoming POs, and false-confident `LOW` labels on insufficient-history clinics.
2. **Counterfactual Decision Intelligence (`backend/app/services/counterfactual_service.py`):** Separated Stage 1 strict feasibility gating from Stage 2 explicit cost-vs-shortage-impact ranking across `DO_NOTHING`, `REDISTRIBUTE`, `PROCURE`, and `HYBRID`, resolving `CF04` without hardcoded exceptions and exposing full 6-axis sensitivity.

Original Milestone 4 artifacts under `benchmarks/` remain untouched. All Milestone 4.1 artifacts reside under `benchmarks/milestone_4_1/`.

---

## 2. Why the Original Stockout Algorithm Failed

Audited across isolated `DEV` (`24` scenarios) and `CALIBRATION` (`30` scenarios) before touching `FINAL_TEST` (`40` scenarios):

1. **Missing Zero-Demand Rows Overestimated Burn (`sum(rows) / len(rows)`):** When a clinic logged dispensing only on active days (e.g., `24` units every `5` days across `30` days = `6` rows), Milestone 4 divided `144 / 6 = 24.0/day` instead of `144 / 30 = 4.8/day`, causing errors up to `+24.0d` (`S02B`, `CAL_2_02` `+16.0d`, `FIN_2_02` `+20.0d` FP).
2. **Equal-Weight 30-Day Mean Lagged Pre-$t_0$ Demand Surges:** When consumption stepped up `2–3×` in the final `4–7` days before prediction (`DEV_3_01`, `CAL_3_01`, `FIN_3_01`), unweighted averaging underestimated burn and missed urgent alerts (`FN`).
3. **Zero Lead-Time Slack on `HIGH` Classification:** Alerting `HIGH` only when `days_until_stockout <= lead_time_days` gave zero margin for order approval, procurement jitter, or variance (`DEV_1_01` exact `5.8d` vs `5d` lead -> `MODERATE` `FN`; `FIN_1_01` exact `7.5d` vs `6d` lead -> `MODERATE` `FN`).
4. **Optimistic Reliance on Unreliable Incoming POs:** `stockout_service.py` ignored `Supplier.reliability_score` (`0.68–0.84`), labeling facilities with `< 4` days shelf stock `MODERATE` solely because an unarrived `ORDERED` PO sat in the pipeline.
5. **False-Confident `LOW` Risk on Cold-Start / Missing History:** Facilities with `days_observed == 0` and non-zero stock received `risk_category = "LOW"` instead of an explicit `INSUFFICIENT_DATA` uncertainty flag.

---

## 3. Mathematical & Implementation Changes Made

### Part A — Stockout Prediction & Alerting (`stockout_service.py`)
1. **Calendar-Span Zero Padding (`_stats_from_dated_rows`):** Queries `(usage_date, quantity_consumed)` inside the 30-day lookback window and zero-pads missing days across `[max(min_usage_date, today - 30d) .. max(max_usage_date, today - 1d)]`, bounded cleanly to `<= 30` days. Genuine new clinics (`S10B`: 3 consecutive days) retain exact `n = 3`, while sparse intermittent logs recover true calendar daily rate.
2. **Shift-Responsive Blended Estimator:** On non-intermittent histories (`days_observed >= 10`, `zero_demand_fraction < 0.45`), if `recent_7d_avg >= 1.25 * mean_val` and `(recent_7d_avg - mean_val) >= 0.4 * std_val`, effective burn blends `0.30 * mean_val + 0.70 * recent_7d_avg` and sets `uncertainty_level = "HIGH"`.
3. **Calibrated Alert Tiers & Uncertainty Exposure (Frozen on `CALIBRATION` Split):**
   - `CRITICAL`: `confirmed_stock == 0`, OR `runway <= 3.0d`, OR `< 0.5 * configured_safety_stock` with zero lead-time inflows.
   - `INSUFFICIENT_DATA`: `confirmed_stock > 0` AND (`calendar_span < 3` OR `avg_daily <= 0`), surfacing `data_reliability = "INSUFFICIENT"` and `uncertainty_level = "HIGH"`.
   - `HIGH`: `runway <= lead_time + 2.0d + (1.0d if CV >= 0.35 else 0.0)` OR `confirmed_stock <= effective_safety_stock` OR PO fragility (`incoming > 0`, `supplier_reliability < 0.88`, `days_without_incoming <= lead_time + 2.0d`).
   - `MODERATE`: `runway <= 2 * lead_time + 2.0d` OR `confirmed_stock <= reorder_point`.
   - `LOW`: healthy buffer above reorder point with adequate history.

### Part B — Two-Stage Counterfactual Impact & Ranking (`counterfactual_service.py`)
1. **Stage 1 Feasibility Gate:** Eliminates options blocked by donor safety-stock limits, recipient no-need checks, Truth Engine quarantines/staleness, expiry absorption caps, or missing cold-chain/handling certification (`rank = None`).
2. **Stage 2 Transparent Cost vs. Criticality-Weighted Impact Model:**
   - **Operational + Wastage Cost (`effective_cost_including_wastage_inr`):** `procurement_cost + transport_cost + storage_handling_cost + extra_wastage_cost` (`COLD_CHAIN` handling `INR 120`, `CONTROLLED` `INR 95`, `AMBIENT` `INR 35`).
   - **Criticality Tier Multiplier (`resolve_medicine_criticality`):** Derived from catalog fields (`CRITICAL_LIFE_SAVING = 3.0x`, `ESSENTIAL_ACUTE = 1.5x`, `STANDARD_ESSENTIAL = 0.75x`, `LOW_PRIORITY = 0.40x`; overridable for sensitivity analysis).
   - **Shortage Impact Reference & Net Trade-Off:**
     $$\text{ImpactRef} = \text{crit\_mult} \times (\Delta\text{Days} \times W_{\text{day}} + \Delta\text{Units} \times \text{UnitCostINR})$$
     $$\text{NetRef} = \text{ImpactRef} - \text{OperationalAndWastageCost}$$
     Where `W_day = INR 180/day` is an explicit configurable reference weight (not a clinical valuation). `DO_NOTHING` holds `NetRef = 0.0`, so negative-utility dispatches lose to `DO_NOTHING`.

---

## 4. Did Missed Stockouts Decrease & Did False Alarms Increase?

Evaluated across `94` synthetic ground-truth ledgers (`DEV=24`, `CALIBRATION=30`, untouched `FINAL_TEST=40`; `benchmarks/milestone_4_1/stockout_baseline_vs_improved.csv`).

![Baseline vs Improved Metrics on Untouched FINAL_TEST](charts/stockout_baseline_vs_improved_metrics.svg)

![False Negatives & False Positives Across Splits](charts/stockout_fn_fp_across_splits.svg)

| Split | Model | N (Finite Time N) | MAE (Days) | RMSE (Days) | Precision | Recall | F1 | TP | FP | FN | TN |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **DEV** | Baseline (M4) | 24 (23) | `2.63` | `4.73` | `0.714` | `0.357` | `0.476` | 5 | 2 | 9 | 8 |
| **DEV** | **Improved (M4.1)** | 24 (22) | **`1.93`** | **`3.84`** | **`0.923`** | **`0.857`** | **`0.889`** | 12 | 1 | **2** | 9 |
| **CALIBRATION** | Baseline (M4) | 30 (28) | `2.49` | `4.69` | `0.800` | `0.471` | `0.593` | 8 | 2 | 9 | 11 |
| **CALIBRATION** | **Improved (M4.1)** | 30 (27) | **`1.67`** | **`3.22`** | **`0.929`** | **`0.765`** | **`0.839`** | 13 | 1 | **4** | 12 |
| **FINAL_TEST (Untouched)** | Baseline (M4) | 40 (38) | `2.42` | `5.11` | `0.923` | `0.480` | `0.632` | 12 | 1 | 13 | 14 |
| **FINAL_TEST (Untouched)** | **Improved (M4.1)** | 40 (36) | **`1.74`** | **`3.80`** | **`1.000`** | **`0.800`** | **`0.889`** | 20 | **0** | **5** | 15 |

### Breakdown on Untouched `FINAL_TEST` (By Scenario Type)
- **Stable (`1_stable_demand`), Seasonal (`4_seasonal_demand`), Supplier Delay (`5_supplier_delay`), Reductions (`7`), Incoming (`8`), Low/Zero (`9`):** **100% Recall (`1.000`) & 100% Precision (`1.000`)** across all 24 scenarios in these 6 classes (eliminating `FIN_1_01`, `FIN_4_01`, `FIN_4_03`, `FIN_5_01`, `FIN_5_03` misses).
- **Intermittent Demand (`2_intermittent_demand`):** MAE dropped **`7.28d -> 1.92d`**, RMSE **`10.42d -> 2.03d`**, and FP dropped **`1 -> 0`** (`Precision: 0.667 -> 1.000`, removing false crisis on `FIN_2_02`).
- **Sudden Spikes (`3_sudden_spike`):** Recall rose **`0.000 -> 0.500`** (`FIN_3_01`, `FIN_3_03` pre-$t_0$ ramps caught; MAE `8.57d -> 6.83d`). Unannounced **post-$t_0$ shocks** (`FIN_3_02`, `FIN_3_04`) remain the 2 residual spike misses because zero pre-$t_0$ signal exists.
- **Variable Lead Time (`6_variable_lead_time`):** Recall rose **`0.000 -> 0.500`** (`FIN_6_03` caught; `FIN_6_02` at `7.0d` missed by `1.0d` margin).
- **Insufficient History (`10_insufficient_history`):** Previously gave `0.50d` finite MAE on 2-day samples and flagged zero-history clinics falsely as `LOW`; now cleanly flags all `<3`-day scenarios as **`INSUFFICIENT_DATA` (`HIGH` uncertainty)**. Because no false alerts were added and `FIN_2_02` was corrected, **false alarms DECREASED (`FP: 1 -> 0` on `FINAL_TEST`, `2 -> 1` on `DEV` and `CALIBRATION`) while missed stockouts fell by 61.5% (`FN: 13 -> 5` on `FINAL_TEST`)**.

---

## 5. Counterfactual Ranking & Sensitivity Analysis (`benchmarks/milestone_4_1/counterfactual_baseline_vs_improved.csv`)

![Counterfactual Criticality Sensitivity](charts/counterfactual_sensitivity_chart.svg)

| Case | Baseline (M4) Winner | Improved (M4.1) Winner | Why Milestone 4.1 Decision Is Defensible |
| --- | --- | --- | --- |
| `CF01` Urgent `Amoxicillin` w/ surplus | `REDISTRIBUTE` | **`REDISTRIBUTE`** | Cuts `12.0d` (`216u`) shortage for `INR 501` (`NetRef +4,845`) |
| `CF02` Well-stocked `DH-NORTH-01` | `DO_NOTHING` | **`DO_NOTHING`** | `REDISTRIBUTE` blocked in Stage 1 (no need); `PROCURE` loses `INR 3,015.5` |
| `CF03` Cold-chain blocked `Insulin` | `PROCURE` | **`PROCURE`** | `REDISTRIBUTE`/`HYBRID` gated out; `CRITICAL_LIFE_SAVING` `x3` justifies `INR 20,670` PO (`NetRef +29,550`) |
| `CF04` Minor `Paracetamol` `30u` gap | `REDISTRIBUTE` | **`DO_NOTHING`** | **Fixed:** `INR 501` dispatch/handling exceeds weighted `1.5d` (`30u`) standard-tier impact `INR 247.5` (`NetRef -253.5`) |
| `CF05` Critical short-dated `Ceftriaxone` | `HYBRID` | **`REDISTRIBUTE`** | Near-expiry transfer saves `13.5d` (`81u`) for `INR 487.86` (`NetRef +22,597`), beating `HYBRID` (`INR 5,570.36`, `NetRef +18,370`) |
| `CF06` Critical `Ceftriaxone` `30u` gap | `REDISTRIBUTE` | **`REDISTRIBUTE`** | Unlike `Paracetamol` (`CF04`), `CRITICAL_LIFE_SAVING` `30u` yields `NetRef +8,452` (`INR 638` dispatch justified) |

### Sensitivity Findings (`benchmarks/milestone_4_1/sensitivity_analysis.csv`)
1. **Transfer Cost (`0.25x -> 5.0x` on `PHC-EAST Amoxicillin`):** Remains `REDISTRIBUTE` across the range (`NetRef +5,194.5 -> +2,981.0`) because `12d` (`216u`) acute shortage impact (`INR 5,346`) dominates dispatch cost up to ~`10x`.
2. **Supplier Lead Time (`2d -> 16d`):** `REDISTRIBUTE` stability rises cleanly as PO lead delays erode `PROCURE` net utility (`+2,918` at `2d` down to **`-3,314.5`** when PO arrives outside the 14d horizon at `16d`).
3. **Medicine Criticality & Shortage-Day Weight (Rank Crossover Proven):** On the `30u Paracetamol` gap (`INR 501` cost), recommendation stays `DO_NOTHING` under `LOW_PRIORITY` (`NetRef -369`), `STANDARD_ESSENTIAL` (`-253.5`), and `ESSENTIAL_ACUTE` (`-6.0`), then **cleanly flips to `REDISTRIBUTE` (`+489.0`) under `CRITICAL_LIFE_SAVING`** (or when `W_day >= INR 800/day`, flipping at `+444.0`).
4. **Demand Surge (`0.5x -> 3.0x`):** Shifts recommendation from `REDISTRIBUTE` (`1.0x`) -> **`HYBRID` (`2.0x`, `3.0x`)** once local surplus bridge alone no longer covers 14-day elevated burn.
5. **Alternative Supply:** When donor stock for `Ceftriaxone 30u` is reserved (`no_donor_surplus`), `REDISTRIBUTE`/`HYBRID` drop cleanly to infeasible (`rank=None`) and Stage 2 selects `PROCURE` (`NetRef +6,672.5`).

---

## 6. Which Assumptions Influence Recommendations

- **`shortage_day_weight_inr = 180` & Criticality Multipliers (`0.40x..3.0x`):** Directly govern break-even between minor `DO_NOTHING` vs low-value dispatch (`CF04` sensitivity axis 3 & 4). Always displayed transparently in `CounterfactualResponse.assumptions`.
- **`RECENT_SHIFT_BLEND = 0.70` & `LEAD_TIME_ALERT_BUFFER_DAYS = 2.0`:** Trade off faster surge response and higher alert recall against short-term responsiveness on non-intermittent consumption swings.
- **`MIN_RELIABLE_OBSERVED_DAYS = 3`:** Assumes `< 3` calendar days cannot establish steady-state consumption reliably (`INSUFFICIENT_DATA`).
- **Fixed Horizon (`14` days counterfactual / `60` days stockout):** Procurement orders arriving past day 14 contribute zero inside-window shortage avoidance (`16d` lead-time sweep).

---

## 7. What Remains Unverified & Generalization Assessment

- **Unverified on PostgreSQL:** Local PostgreSQL remains blocked by missing `.env`/`MEDGUARD_DATABASE_URL`, password prompt (`fe_sendauth`), and stopped Docker daemon; SQLite test verification (`38/38` passed) does not certify PostgreSQL server execution or lock contention.
- **Generalization Across Unseen Synthetic Scenarios:** Improvements generalized cleanly without overfitting from `CALIBRATION` (`F1: 0.593 -> 0.839`, `MAE: 2.49 -> 1.67`) to untouched `FINAL_TEST` (`F1: 0.632 -> 0.889`, `MAE: 2.42 -> 1.74`, `FP: 1 -> 0`, `FN: 13 -> 5`).
- **Clinical / Real-World Non-Claim:** Unannounced post-$t_0$ outbreaks cannot be predicted from backward-looking ledgers alone, and synthetic ledger performance does not measure real hospital supply outcomes.

---

## 8. Regression & Build Verification

- **Backend Test Suite:** `cd backend; .\.venv\Scripts\pytest.exe -v` -> **38 / 38 passed** (`tests/test_milestone4_1_regressions.py` + `tests/test_milestone4_regressions.py` + all existing Milestone 1–3 tests).
- **Frontend Build:** `cd frontend; cmd /c "npm run build"` (`tsc --noEmit && vite build`) -> **passed (`✓ built in 10.30s`)**.
- **Deliverables Generated Under `benchmarks/milestone_4_1/`:**
  - `DECISION_INTELLIGENCE_REPORT.md`
  - `stockout_baseline_vs_improved.csv`, `stockout_scenario_metrics.csv`
  - `counterfactual_baseline_vs_improved.csv`, `sensitivity_analysis.csv`
  - `scenario_definitions.json`
  - `scripts/`: `scenarios_m41.py`, `dev_calibration_study.py`, `calibrate_stockout.py`, `evaluate_m41_stockout.py`, `evaluate_m41_counterfactuals.py`, `generate_m41_charts.py`, `run_m41_benchmarks.py`
  - `charts/`: `stockout_baseline_vs_improved_metrics.svg`, `stockout_fn_fp_across_splits.svg`, `counterfactual_sensitivity_chart.svg`
