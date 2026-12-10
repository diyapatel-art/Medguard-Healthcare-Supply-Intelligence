# MEDGUARD — Milestone 4.2 Independent Adversarial Audit Report

> **Synthetic Benchmark & Scope Disclosure:** All quantitative evaluations in Milestones 4, 4.1, and 4.2 run against **100% synthetic facility, supplier, medicine, and ledger fixtures** inside in-memory/local SQLite environments. No clinical outcomes, hospital telemetry, or production PostgreSQL execution are claimed where unverified. Original Milestone 4 (`benchmarks/`) and Milestone 4.1 (`benchmarks/milestone_4_1/`) archives remain unmodified.

---

## 1. Benchmark Integrity & Independent Metric Recomputation

Audited directly from [`stockout_scenario_metrics.csv`](../milestone_4_1/stockout_scenario_metrics.csv), [`scenarios_m41.py`](../milestone_4_1/scripts/scenarios_m41.py), and live execution via [`run_m42_audit.py`](scripts/run_m42_audit.py):

1. **Split Disjointness & Sample Counts (`split_independence_audit.json`):** `DEV` (`24`), `CALIBRATION` (`30`), and `FINAL_TEST` (`40`) total `94` disjoint scenarios (`disjoint_ids = true`). Parameter tuning (`MIN_RELIABLE_OBSERVED_DAYS = 3`, `RECENT_SHIFT_BLEND = 0.70`, `LEAD_TIME_ALERT_BUFFER_DAYS = 2.0`, `SUPPLIER_RELIABILITY_FRAGILITY_THRESHOLD = 0.88`) remained fixed across `FINAL_TEST`.
2. **Zero Future-Leakage Audit:** Across all `40` `FINAL_TEST` scenarios, mutating post-$t_0$ ground-truth arrays (`future_daily_demand_60d` to `999/day`, `actual_lead_time_days + 30`, dropping `actual_incoming_arrivals`, injecting `+5,000` shrinkage) produced `0` changes (`final_test_leakage_failures = []`) in predicted burn, days-until-stockout, or risk labels.
3. **Reproducibility:** Live Milestone 4.2 runs match [`stockout_scenario_metrics.csv`](../milestone_4_1/stockout_scenario_metrics.csv) across all `94` scenarios (`reproducibility_exact_match_vs_m41_csv = true`), showing the Milestone 4.2 reporting-gap guard causes **zero regression** on existing benchmarks.
4. **Statistical Reporting Discrepancy Found — Unmatched Sample Size `N`:** Milestone 4.1 compared `BASELINE_M4` MAE/RMSE on `N = 38` finite predictions against `IMPROVED_M41` on `N = 36` (excluding `FIN_10_01` and `FIN_10_03` / `FIN_10_02` and `FIN_10_04` `<3`-day cold-start scenarios cleanly downgraded to `INSUFFICIENT_DATA`). Strictly paired **`COMMON_N_36`** recomputation confirms the improvement holds when evaluated on the exact same `36` cases:

| Split | Scope | Model | N (Finite) | MAE (d) | RMSE (d) | Recall | Precision | F1 | TP / FP / FN / TN |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `FINAL_TEST` | `ALL_REPORTED` | `BASELINE_M4` | 40 (38) | `2.42` | `5.11` | `0.480` | `0.923` | `0.632` | `12 / 1 / 13 / 14` |
| `FINAL_TEST` | `ALL_REPORTED` | `IMPROVED_M41` / `M4.2 LIVE` | 40 (36) | `1.74` | `3.80` | `0.800` | `1.000` | `0.889` | `20 / 0 / 5 / 15` |
| `FINAL_TEST` | `COMMON_N_36` (Paired) | `BASELINE_M4` | 36 (36) | `2.53` | `5.25` | `0.522` | `0.923` | `0.667` | `12 / 1 / 11 / 12` |
| `FINAL_TEST` | `COMMON_N_36` (Paired) | `IMPROVED_M41` / `M4.2 LIVE` | 36 (36) | `1.74` | `3.80` | `0.870` | `1.000` | `0.930` | `20 / 0 / 3 / 13` |
| `FINAL_TEST` | `INSUFFICIENT_AS_AUDIT_ESCALATION` | `MILESTONE_4_2_LIVE` | 40 (36) | `1.74` | `3.80` | `0.880` | `0.917` | `0.898` | `22 / 2 / 3 / 13` |

*(Full split/category breakdowns archived in [`recomputed_metrics.csv`](recomputed_metrics.csv) and [`category_recomputed.csv`](category_recomputed.csv).)*

### Synthetic Collinearity Artifact Identified (`5_supplier_delay`)
While `5_supplier_delay` achieved `1.000` recall and `0` FP on `FINAL_TEST`, inspecting [`category_recomputed.csv`](category_recomputed.csv) reveals a **synthetic collinearity weakness**:
- All `5_supplier_delay` fixtures assign `supplier_reliability_score` in `[0.70, 0.77]` (`FINAL_TEST`) and `[0.68, 0.84]` across generators, whereas `8_incoming_orders` uses `0.95`.
- Because `SUPPLIER_RELIABILITY_FRAGILITY_THRESHOLD = 0.88` only classifies `HIGH` risk (`po_fragile`) without shifting the runway estimate (`MAE = 5.0d` unchanged between baseline and M4.1/4.2), a supplier with a nominally high score (`>= 0.88`) experiencing an unannounced transit delay would **not** trigger `po_fragile` protection.

---

## 2. Challenging the 80% Recall Result — All 5 `FINAL_TEST` False Negatives

From [`fn_case_analysis.csv`](fn_case_analysis.csv), the 5 residual misses on `FINAL_TEST` break into three distinct mechanisms:

| Scenario | Actual Stockout | Baseline Pred / Risk | M4.1/4.2 Pred / Risk | Uncertainty / Reliability | Root Cause & Pre-$t_0$ Preventability |
| --- | --- | --- | --- | --- | --- |
| `FIN_3_02` | `6.9d` | `20.8d` / `LOW` | `20.8d` / `LOW` | `LOW` / `RELIABLE` | **Post-$t_0$ sudden spike** (`err=13.9d`). Zero pre-$t_0$ signal in 30d history. **Not predictable** from historical ledger alone. |
| `FIN_3_04` | `4.8d` | `14.5d` / `LOW` | `14.5d` / `LOW` | `LOW` / `RELIABLE` | **Post-$t_0$ sudden spike** (`err=9.7d`). Zero pre-$t_0$ signal in 30d history. **Not predictable** from historical ledger alone. |
| `FIN_6_02` | `6.9d` | `7.0d` / `MODERATE` | `7.0d` / `MODERATE` | `HIGH` / `RELIABLE` | **Exact `0.1d` boundary miss.** Runway forecast `7.0d` vs `6.9d` (`actual_lt=8d`, `configured_lt=4d`) missed binary `HIGH` threshold (`<= 6.0d`), despite `uncertainty_level = HIGH`. Partially addressable by widening uncertain lead-time buffer, at risk of FP rise. |
| `FIN_10_01` | `4.0d` | `None` / `LOW` | `None` / `INSUFFICIENT_DATA` | `HIGH` / `INSUFFICIENT` | **Zero-history cold start (`0` rows, `60u`).** M4.1 removed false `LOW` confidence, yet binary scorer counts `INSUFFICIENT_DATA` as `FN`. Preventable **operationally** via mandatory audit escalation of `INSUFFICIENT_DATA` (`Recall -> 0.880`, `FP -> 2`). |
| `FIN_10_03` | `4.0d` | `None` / `LOW` | `None` / `INSUFFICIENT_DATA` | `HIGH` / `INSUFFICIENT` | **Zero-history cold start (`0` rows, `40u`).** Same operational audit escalation gap as `FIN_10_01`. |

**Critical Takeaway:** Only `1` of `5` misses (`FIN_6_02`) had actionable historical telemetry (`0.1d` forecast error); `2` (`FIN_3_02`, `FIN_3_04`) reflect physics-impossible unannounced future shocks, and `2` (`FIN_10_01`, `FIN_10_03`) expose an operational governance gap where `INSUFFICIENT_DATA` must trigger mandatory shelf/consumption audits rather than silent triage pass-through.

---

## 3. Confirmed Defect Fixed — Unconditional Zero-Padding Under Reporting Outages

### Adversarial Flaw Confirmed in Milestone 4.1
In Milestone 4.1, `_stats_from_dated_rows` in [`stockout_service.py`](../../backend/app/services/stockout_service.py) padded **every** unlogged calendar date inside `[start_d .. full_end]` as `0` consumption without checking whether reporting was actually active. During telemetry blackouts, delayed physical counts, or partial batch updates, this silently diluted true daily burn downward (cutting burn by ~50% on a 14-day outage) and produced dangerous false `LOW` predictions.

### Fix Implemented & Verified (`stockout_service.py` + `missing_data_sensitivity.csv`)
`_stats_from_dated_rows` and `predict_facility_medicine_stockout` now inspect explicit zero-demand rows (`quantity_consumed == 0`), trailing gaps, internal blackouts, and physical verification timestamps (`InventoryRecord.last_verified_at`), distinguishing genuine intermittent demand from reporting gaps:
- Trailing outages (`>= 7d` without explicit `0` rows), internal blackouts (`>= 7d` without explicit `0` rows), delayed syncs (`verification_age >= 5d` with `>= 3` unlogged days or `>= 7d` with `>= 2d` trailing gap), and sudden contiguous logging drops under partial verification are **excluded from zero-padding** and surface `data_reliability` = `"REPORTING_GAP"` / `"DELAYED_SYNC"` and `uncertainty_level = "HIGH"`.
- Explicit `0` logs or fresh periodic intermittent schedules remain calendar-padded cleanly (`INTERMITTENT`).

| Scenario (`missing_data_sensitivity.csv`) | True Burn / Runway | M4.1 Unconditional Zero-Pad | Milestone 4.2 Guard Output | Risk / Reliability / Uncertainty |
| --- | --- | --- | --- | --- |
| `MD_01_genuine_zero_demand` (explicit `0`-rows, `1d` verified) | `6.0/d` (`23.3d`) | `6.0/d` (`23.3d`) | `6.0/d` (`23.3d`) | `LOW` / `INTERMITTENT` / `HIGH` (CV) |
| `MD_02_missing_reporting_days` (`12d` internal blackout, no `0`-rows) | `25.0/d` (`6.0d`) | `15.0/d` (`10.0d`, err `10.0`) | **`25.0/d` (`6.0d`, err `0.0`)** | `HIGH` / `REPORTING_GAP` / `HIGH` |
| `MD_03_facility_reporting_outage` (`14d` trailing blackout, no `0`-rows) | `30.0/d` (`6.0d`) | `16.0/d` (`11.2d`, err `14.0`) | **`30.0/d` (`6.0d`, err `0.0`)** | `HIGH` / `REPORTING_GAP` / `HIGH` |
| `MD_04_delayed_data_sync` (`9d` stale sync, `4d` unlogged trailing gap) | `22.0/d` (`5.0d`) | `19.07/d` (`5.8d`, err `2.93`) | **`22.0/d` (`5.0d`, err `0.0`)** | `HIGH` / `DELAYED_SYNC` / `HIGH` |
| `MD_05_partial_inventory_update` (fresh `80u` + `12d` quarantined `200u` + `4d` drop) | `20.0/d` (`4.0d`) | `17.33/d` (`4.6d`, err `2.67`) | **`20.0/d` (`4.0d`, err `0.0`)** | `HIGH` / `REPORTING_GAP` / `HIGH` |

---

## 4. Counterfactual Utility & Assumption Sensitivity Audit

Audited [`counterfactual_service.py`](../../backend/app/services/counterfactual_service.py) across `42` combinations (`CF01..CF06` x `shortage_day_weight_inr in {0, 50, 90, 180, 360, 720, 1500}` WITH and WITHOUT the `avoided_units * unit_cost_inr` term; archived in [`counterfactual_assumption_sensitivity.csv`](counterfactual_assumption_sensitivity.csv)):

1. **Double-Counting / Paper-Margin Artifact Confirmed (`CF03` Insulin):** Because `shortage_impact_value_inr` summed `avoided_days * W_day + avoided_units * unit_cost_inr` inside `crit_mult` (`1.4x–3.0x`) and subtracted `effective_cost_including_wastage_inr` (which charges `1.0x * unit_cost_inr`), expensive unit costs (`Insulin = INR 420`) created an automatic `+(crit_mult - 1.0) * unit_cost_inr` paper surplus even at `W_day = 0.0 INR/day`. Removing the unit-cost term flips `CF03` from `PROCURE` to `DO_NOTHING` across all tested weights (`0..1500 INR/day`).
2. **Threshold Weight Sensitivity (`CF04` Paracetamol):** `CF04` remains `DO_NOTHING` across `[0..360 INR/day]` (`0.5x–2.0x` default), flipping to `REDISTRIBUTE` at `>= 720 INR/day`.
3. **Fix Applied (`counterfactual_service.py`):** While preserving existing API/schema compatibility, every run now evaluates assumption stability across `[0.5x, 2.0x] W_day` and pure-day-weight (excluding `unit_cost` overlap), setting `assumption_sensitive = True` and emitting explicit warnings in `assumptions` and `ranking_rationale` (clarifying `net_benefit_reference_inr` is a **parameterized decision index, not audited accounting profit**). On `CF03`, `assumption_sensitive` now triggers `True`.

---

## 5. PostgreSQL Execution Blocker & Test / Build Verification

1. **PostgreSQL Status ([`postgresql_status.json`](postgresql_status.json)):** Local Windows service `postgresql-x64-18` is running on `127.0.0.1:5432` (`pg_isready` returns `accepting connections`), but non-interactive `psql -w` fails with `fe_sendauth: no password supplied`; `MEDGUARD_DATABASE_URL` and `backend/.env` are unset; Docker Desktop Linux Engine daemon is stopped. Alembic migrations (`test_alembic_upgrade_and_downgrade_cycle_on_sqlite`) and all intelligence/security suites are verified on **SQLite only**. Live PostgreSQL execution remains **UNVERIFIED**.
2. **Automated Test Suite (`pytest`):** Added [`test_milestone4_2_audit.py`](../../backend/tests/test_milestone4_2_audit.py) (`3` tests covering reporting outages, delayed sync vs explicit zeros, and counterfactual assumption-sensitivity flags). Full backend verification: **`41 passed, 4 warnings in 42.66s`** (`0` failures, `0` skipped).
3. **Frontend Production Build (`npm run build`):** Passed cleanly (`tsc --noEmit && vite build`, `✓ built in 12.15s`, `3141` modules).

---

## 6. Final Verdict on Milestone 4.1 Claims

| Milestone 4.1 Claim | Verdict | Basis from Milestone 4.2 Audit |
| --- | --- | --- |
| **Synthetic `FINAL_TEST` recall rose `48% -> 80%` with `FP: 1 -> 0` and zero pre-$t_0$ leakage** | **Survives Independent Scrutiny** | Confirmed under disjoint splits (`94` scenarios), zero future-leakage tests (`40/40`), exact `100%` reproducibility, and strict paired `COMMON_N_36` (`52.2% -> 87.0%`). |
| **`MAE` fell `2.42d -> 1.74d` (`FINAL_TEST`)** | **Needs Qualification** | Reported `N=38` vs `N=36` mismatch; strictly paired `COMMON_N_36` MAE reduction (`2.53d -> 1.74d`) actually slightly strengthens the delta, provided the exclusion of cold-start `INSUFFICIENT_DATA` rows is disclosed. |
| **Zero-padding (`_stats_from_dated_rows`) safely solves intermittent-demand errors** | **Needs Qualification** (Fixed in M4.2) | True only when unlogged days are genuine zeros; previously misclassified 14-day reporting outages and delayed syncs (`50%` burn underestimation). Mitigated in Milestone 4.2 via `REPORTING_GAP` / `DELAYED_SYNC` guards. |
| **`100%` Recall on `5_supplier_delay` reflects robust supplier-delay forecasting** | **Needs Qualification** | Relies on synthetic `supplier_reliability < 0.88` collinearity (`0.70–0.77` vs `0.95` elsewhere); predicted stockout days remain off (`MAE = 5.0d`). |
| **`NetRef` represents monetized economic benefit (`INR`) over operational cost** | **Must Be Withdrawn** (Re-framed in M4.2) | Heuristic `W_day` + `unit_cost_inr` inside `crit_mult` double-counts shortage volume and inflates procurement utility on costly drugs (`CF03`). Reframed in M4.2 as a parameterized heuristic ranking index with automatic `assumption_sensitive` disclosure. |
| **PostgreSQL production readiness validated alongside SQLite** | **Must Be Withdrawn / Unverified** | PostgreSQL requires credentials/Docker unavailable in this session; only SQLite runtime and Alembic SQLite cycles were executed. |
