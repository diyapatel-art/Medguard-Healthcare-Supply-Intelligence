# MEDGUARD — Milestone 4 Intelligence, Safety & Evidence Benchmark Report

> **Synthetic Data & Simulation Notice:** All healthcare facilities, suppliers, medicines, batches, consumption figures, courier zones, and disruption stress tests evaluated in this benchmark are **100% synthetic demonstration data**. No real hospital, supplier, government registry, courier fleet, or clinical GPS telemetry is connected or implied.

---

## A. Executive Summary

An engineering audit, invariant verification, security regression check, and scale benchmark was executed across MEDGUARD's backend intelligence, Truth Engine, dispatch concurrency, counterfactual decision simulator, Digital Twin, and Alembic migration stack.

### What Passed
- **Backend Automated & Regression Suite:** **33 / 33 tests passing** (`backend/.venv/Scripts/pytest.exe -v` on isolated SQLite test databases: `27` existing tests + `6` new Milestone 4 regression tests covering concurrency, multi-anomaly Truth Engine handling, recipient need guards, counterfactual baseline selection, shortage conservation, cross-facility RBAC, secret non-exposure, and Alembic upgrade/downgrade).
- **Frontend Production Build:** `tsc --noEmit && vite build` passed (`✓ built in 11.06s`, 0 TypeScript or bundle errors).
- **Inventory Truth Engine & Redistribution Safety Benchmarks:** **13 / 13 invariant checks passed** (`benchmarks/redistribution_safety_results.csv`), including concurrent thread-pool transfer approval protection (`[200, 409]`).
- **Digital Twin Conservation & Determinism:** **5 / 5 scenarios passed** (`DEMAND_SPIKE`, `SUPPLIER_DELAY`, `WAREHOUSE_DISRUPTION`, `MEDICINE_UNAVAILABLE`, `MULTI_FACILITY_SHORTAGE`), with identical repeated runs and zero unbudgeted shortage-unit discrepancy (`shortage_before - shortage_after <= allocated_units`).
- **Performance Optimization Verified at Scale (`5 -> 500` facilities):** Eliminated `O(N)` N+1 query loops across `stockout_service.py`, `expiry_service.py`, and `network_simulation_service.py`, cutting `500`-facility (`2,500` inventory pairs / `75,000` consumption rows) SQL queries from **`15,004 -> 9`** (`Stockout Predictions`) and **`32,382 -> 12`** (`Digital Twin`), and latency from **`46.2s -> 4.0s`**.

### What Failed / Limitations Exposed
- **Stockout Prediction Sensitivity to Spikes, Missing Zero Rows & Delays:** Across 20 leak-free synthetic ground-truth ledgers, stationary/well-logged scenarios achieved `0.0` days error, while sparse/events-only zero omission (`+24.0d` error), sudden 3× demand spikes (`+12.0d`), delayed POs (`+10.0d`), and `0`-row cold starts pulled aggregate finite `MAE` to **`3.29` days** and `RMSE` to **`6.82` days**. Under a strict emergency binary trigger (`CRITICAL`/`HIGH` only vs actual stockout within `lead_time + 3d`), **Precision = `0.800`**, **Recall = `0.364`**, **F1 = `0.500`** (`TP=4, FP=1, FN=7, TN=8`), highlighting why `MODERATE` (reorder-point crossing) must also trigger operational alerts.
- **Economic Cost-Benefit Guardrail in Counterfactuals:** In `CF04_cost_exceeds_avoided_shortage_value`, small urgent transfers of cheap medicines (`Paracetamol` at `INR 2/unit`, avoided shortage value `INR 60`) still rank `REDISTRIBUTE` (`INR 466` dispatch fee) over `DO_NOTHING` because counterfactual ranking sorts lexicographically by `(expected_shortage_days, total_cost_inr)` without a clinical-value-vs-logistics threshold.

### What Remains Unverified
- **Live PostgreSQL Execution & PostgreSQL `SELECT ... FOR UPDATE` Row Locks:** **BLOCKED** in this environment (see Section F). All tests and benchmarks ran against isolated SQLite engines; PostgreSQL runtime semantics, native server row-locking contention, and PostgreSQL Alembic DDL execution were not executed directly.

---

## B. Stockout Prediction Performance (vs. Ground Truth)

Audited `backend/app/services/stockout_service.py` using `benchmarks/scripts/benchmark_stockout.py` across 20 deterministic ground-truth ledgers spanning all 10 scenario classes (`prediction_reference_date = 2026-06-15`, `horizon_days = 60`, strictly zero future leakage).

![Stockout Prediction vs Ground Truth Chart](charts/stockout_accuracy_chart.svg)

### Summary Metrics (`benchmarks/scenario_definitions.json`)
- **Total Scenarios:** `20` (`19` finite comparable stockout-time pairs; `1` unprojectable cold start `S10A` with `0` historical rows)
- **Mean Absolute Error (MAE):** **`3.29` days**
- **Root Mean Squared Error (RMSE):** **`6.82` days**
- **Emergency Alert (`risk_category in {CRITICAL, HIGH}` vs actual stockout `<= lead_time + 3d`):**
  - `TP = 4`, `FP = 1`, `FN = 7`, `TN = 8`
  - **Precision:** `0.800` | **Recall:** `0.364` | **F1:** `0.500`
- **Calibration Note:** MEDGUARD implements deterministic statistical arithmetic (mean, sample standard deviation, lead-time $Z=1.65$ safety buffer, day-by-day simulation) — **not** machine learning and **no** probabilistic calibration metrics exist or are claimed.

### Scenario-Level Breakdown (`benchmarks/stockout_metrics.csv`)

| Scenario ID | Category | Predicted (Days / Risk) | Actual Ground Truth | Abs Error | Outcome | Diagnostic Finding |
| --- | --- | --- | --- | --- | --- | --- |
| `S01A_stable_critical` | Stable demand | `4.5d` (`MODERATE`) | `4.5d` | `0.0d` | `FN` | Runway exact; classified `MODERATE` (> 4d lead) despite `<5d` runout |
| `S01B_stable_safe` | Stable demand | `30.0d` (`LOW`) | `30.0d` | `0.0d` | `TN` | Exact forecast on constant demand |
| `S02A_intermittent_with_zeros` | Intermittent | `10.4d` (`MODERATE`) | `14.1d` | `3.7d` | `TN` | Stationary mean smooths 5-day burst cadence |
| `S02B_intermittent_missing_zero_rows` | Intermittent | `5.0d` (`HIGH`) | `29.0d` | `24.0d` | `FP` | **Failure case:** `sum(rows)/len(rows)` treats 6 logged bursts as daily burn (`24/d` vs `4.8/d`) |
| `S03A_sudden_3x_spike` | Sudden spike | `18.0d` (`LOW`) | `6.0d` | `12.0d` | `FN` | **Failure case:** unannounced post-$t_0$ spike cannot be seen in lookback window |
| `S03B_recent_ramp_before_t0` | Sudden spike | `10.3d` (`LOW`) | `4.6d` | `5.7d` | `FN` | Equal 30-day weighting reacts slowly to 5-day step-up (`8 -> 24/d`) |
| `S04A_seasonal_low_runway` | Seasonal | `5.9d` (`MODERATE`) | `3.8d` | `2.1d` | `FN` | Flat mean slightly overestimates runway before rising seasonal peak |
| `S04B_seasonal_buffer_adequate` | Seasonal | `22.3d` (`LOW`) | `20.0d` | `2.3d` | `TN` | Cycle averaging error within 2.3 days |
| `S05A_po_delayed_past_runout` | Supplier delay | `15.0d` (`MODERATE`) | `5.0d` | `10.0d` | `FN` | **Failure case:** optimistic trust in PO expected day 3 fails when PO slips to day 9 |
| `S05B_po_slight_delay_within_buffer` | Supplier delay | `17.0d` (`LOW`) | `17.0d` | `0.0d` | `TN` | Existing stock absorbs 2-day transit delay |
| `S06A_variable_lead_time_understated` | Var. lead time | `7.2d` (`MODERATE`) | `7.2d` | `0.0d` | `TN` | Runway exact; configured lead time understates replenishment cycle |
| `S06B_variable_lead_time_with_po_jitter` | Var. lead time | `18.4d` (`LOW`) | `18.3d` | `0.1d` | `TN` | High variance buffer (`std=11.19`) absorbs jitter accurately |
| `S07A_unverified_excluded_plus_breakage` | Reductions | `6.7d` (`MODERATE`) | `4.0d` | `2.7d` | `FN` | Truth Engine correctly excluded 140 invalid units; day-1 40u breakage unexpected |
| `S07B_quarantined_excluded_accurately` | Reductions | `1.0d` (`CRITICAL`) | `1.0d` | `0.0d` | `TP` | Quarantined 880u spike excluded; true shelf crisis caught |
| `S08A_incoming_transfer_and_po` | Incoming orders | `17.0d` (`MODERATE`) | `17.0d` | `0.0d` | `TN` | Transfer + PO arrivals modeled accurately day-by-day |
| `S08B_incoming_too_small_for_gap` | Incoming orders | `1.5d` (`CRITICAL`) | `1.5d` | `0.0d` | `TP` | Detects mid-week stockout gap before day-4 PO arrives |
| `S09A_zero_confirmed_stock` | Zero stock | `0.0d` (`CRITICAL`) | `0.0d` | `0.0d` | `TP` | Immediate critical flag on 0 confirmed units |
| `S09B_critical_low_below_2d` | Low stock | `1.5d` (`CRITICAL`) | `1.5d` | `0.0d` | `TP` | Exact short-runway critical classification |
| `S10A_zero_history_with_hidden_demand` | Missing history | `UNAVAILABLE` (`LOW`) | `5.0d` | `N/A` | `FN` | Quantitatively unprojectable without history; safety-stock threshold only fallback |
| `S10B_short_3day_noisy_history` | Short history | `10.0d` (`LOW`) | `10.0d` | `0.0d` | `TN` | Unbiased short-window mean; `std=7.21` increases dynamic buffer |

### Evidence-Backed Algorithmic Recommendations
1. **Calendar-day denominator option (`sum(qty) / active_calendar_span`):** Eliminates the `24.0d` error in `S02B` when dispensing records omit explicit zero-consumption days.
2. **Recency weighting (e.g., 7-day / 30-day EWMA):** Reduces lag on `S03B` recent demand ramps (`5.7d` error) without black-box complexity.
3. **Configurable supplier-reliability haircut on unarrived POs:** Incorporating `Supplier.reliability_score` flags `S05A`-style transit risk before PO delay causes silent stockouts.

---

## C. Truth Engine & Redistribution Safety Invariants (`benchmarks/redistribution_safety_results.csv`)

All **6 Truth Engine rules** and **7 Redistribution safety invariants** passed after fixing defects identified during this audit:

| Check ID | Invariant / Rule Tested | Result | Verified Outcome Summary |
| --- | --- | --- | --- |
| `TE01` | Negative inventory rejected | **PASS** | `422 IMPOSSIBLE_STOCK`; stock unchanged; phantom 0-qty record no longer created |
| `TE02` | Duplicate `transaction_ref` blocked | **PASS** | `409 DUPLICATE_TRANSACTION`; prevents double counting |
| `TE03` | Expiry `<=` manufacturing blocked | **PASS** | Reported `140`, confirmed `0`, `blocks_transfer=True` |
| `TE04` | Unexplained jump quarantined | **PASS** | Reported `900`, confirmed `0`, quarantined jump flagged |
| `TE05` | Stale verification (`>= 30d`) excluded | **PASS** | Reported `480`, confirmed `0` |
| `TE06` | Multi-anomaly (`EXPIRY_CONTRADICTION + STALE + QUARANTINED`) | **PASS** | Both open issues logged with plain-language cause, block, and action; partial resolution keeps `confirmed=0` |
| `RD01` | Source never falls below `safety_stock + lead_time_demand` | **PASS** | All 3 candidate donors maintain `remaining >= protected_reserve` |
| `RD02` | Insufficient surplus rejected transparently | **PASS** | `CHC-WEST-01` rejected (`35 <= 40` reserve) with arithmetic explanation |
| `RD03` | Zero-need recipient blocked in auto-plan | **PASS** | `DH-NORTH-01` (`LOW`, `ROP` met) returns `feasible=False, target=0` |
| `RD04` | Near-expiry capped to receiver consumable units | **PASS** | `10d`-expiry donor batch capped strictly to `145` (`<= int(18 * 9 * 0.9)`) |
| `RD05` | Stale/invalid/quarantined excluded as donors | **PASS** | `PHC-SOUTH-01` `B-MET-26A` (`STALE`) excluded with `480` units noted |
| `RD06` | Cold-chain handling enforced | **PASS** | Non-cold-chain `PHC-EAST-01` blocked for Insulin (`COLD_CHAIN`) |
| `RD07` | Concurrent transfer approval race (`ThreadPoolExecutor`) | **PASS** | Two `100`-unit requests over `150` surplus yielded `[200, 409]`; remaining `140 >= 90` |

---

## D. Intervention Effectiveness (Counterfactuals & Digital Twin)

Evaluated via `benchmarks/scripts/benchmark_simulations.py` (`benchmarks/simulation_comparison.csv`).

![Counterfactual Strategy Comparison](charts/counterfactual_shortage_chart.svg)

### Counterfactual Case Studies (`14`-Day Horizon)
1. **When Intervention Improves Outcomes (`CF01`):** `PHC-EAST-01` Amoxicillin (`36` confirmed, `18/d`) cuts shortage from `12.0d` (`DO_NOTHING`, `INR 0`) to `0.0d` via `REDISTRIBUTE` (`INR 466.0`, `0.63h` transit) while leaving donor `risk = NONE`.
2. **When Doing Nothing Wins (`CF02`):** Well-stocked `DH-NORTH-01` (`1,370` units) achieves `0.0d` shortage at `INR 0`. Following our counterfactual ranking fix, `recommended_strategy` selects `DO_NOTHING` instead of spending `INR 2,998` on procurement.
3. **When Procurement Arrives Too Late (`CF03`):** Cold-chain clinic `PHC-EAST-01` Insulin is blocked from redistribution (`REDISTRIBUTE` infeasible), and direct `PROCURE` leaves `5.0d` unmet shortage (`120h` lead time vs `0` stock) at `INR 20,610`.
4. **When Logistics Cost Exceeds Avoided Shortage Value (`CF04`):** Transferring `30` units of `INR 2/unit` Paracetamol avoids `INR 60` in drug value while incurring `INR 466` dispatch transport (`7.8×` unit value). MEDGUARD accurately reports both figures side-by-side (`INR 466` vs `12.5d` residual shortage), letting human administrators apply clinical urgency judgment.
5. **Near-Expiry Mitigation vs Capacity Limits (`CF05`):** A `15d` batch from `CHC-WEST-01` is automatically capped at `81` consumable units (`REDISTRIBUTE`, `0.5d` residual shortage), while `HYBRID` adds `14` procured units (`0.0d` residual shortage).

### Supply Network Digital Twin Validation (`DT01..DT05`)
- All **5 scenarios** (`DEMAND_SPIKE`, `SUPPLIER_DELAY`, `WAREHOUSE_DISRUPTION`, `MEDICINE_UNAVAILABLE`, `MULTI_FACILITY_SHORTAGE`) passed **exact deterministic repeatability** (`run A == run B`) and **shortage conservation** (`shortage_before - shortage_after <= total_allocated`).
- Under `WAREHOUSE_DISRUPTION` (`DT03`), `HUB-CENTRAL-01` (`911` affected downstream units) was **never recommended** as a donor (`hub_excluded=True`), and post-intervention allocation from peripheral facilities reduced remaining shortage units cleanly (`911 -> 0` on covered pairs; `7` critical/disrupted counts retained for offline warehouse pairs).

---

## E. Performance & Scale Validation (`benchmarks/performance_results.csv`)

Measured on isolated SQLite datasets from **5 facilities (`750` consumption rows)** up to **500 facilities (`2,500` facility-medicine records / `75,000` consumption rows)**.

![Backend Scaling Performance Chart](charts/performance_scaling_chart.svg)

### Measured Impact of Eliminating N+1 Queries at 500 Facilities

| Operation (`500 Facilities`, `2,500 Records`, `75,000 Rows`) | Baseline (Before Fix) | Optimized (After Prefetch) | Speedup / Reduction |
| --- | --- | --- | --- |
| `service:list_stockout_predictions` | `23,305.56 ms` / `15,004 SQL` | **`3,041.85 ms` / `9 SQL`** | **7.7× faster · 99.94% fewer queries** |
| `service:analyze_expiry_and_fefo` | `5,312.75 ms` / `3,127 SQL` | **`1,165.65 ms` / `3 SQL`** | **4.6× faster · 99.90% fewer queries** |
| `service:run_network_simulation` | `46,176.69 ms` / `32,382 SQL` | **`4,014.29 ms` / `12 SQL`** | **11.5× faster · 99.96% fewer queries** |
| `api:GET_/stockout-predictions` | `21,476.47 ms` / `15,005 SQL` | **`2,834.77 ms` / `10 SQL`** | **7.6× faster (`~20.9 MB` heap)** |
| `api:POST_/simulations/network` | `48,898.91 ms` / `32,383 SQL` | **`4,228.90 ms` / `13 SQL`** | **11.6× faster (`~20.9 MB` heap)** |

*Scale progression after optimization (`list_stockout_predictions`): `54.0 ms` (`5` fac) -> `141.4 ms` (`25` fac) -> `527.0 ms` (`100` fac) -> `3,041.9 ms` (`500` fac), remaining linear $O(N)$ in pairs processed with constant SQL query counts (`9` queries).*

---

## F. PostgreSQL vs. SQLite Verification Status

| Environment | Status | Details |
| --- | --- | --- |
| **SQLite** | **VERIFIED** | Full 33-test `pytest` suite, Alembic `upgrade head -> downgrade base -> upgrade head`, thread-pool concurrency locks, and 500-facility scale benchmark executed directly on SQLite (`timeout=30`). |
| **PostgreSQL** | **BLOCKED / UNVERIFIED** | Local `postgresql-x64-18` daemon on `127.0.0.1:5432` requires password authentication (`psql -w` failed with `fe_sendauth: no password supplied`), `MEDGUARD_DATABASE_URL` / `backend/.env` are unset, Docker Desktop Linux Engine daemon is stopped (`//./pipe/dockerDesktopLinuxEngine` unavailable), and the workspace `postgres` MCP targets an unrelated schema (`crops`, `farms`, `fertilizers`, etc.). PostgreSQL migrations, server-side `FOR UPDATE` row locks, and constraint execution remain **unverified** and are not substituted with SQLite claims. |

---

## G. Scope, Limitations & Disclaimers

1. **Synthetic Data Only:** Every facility coordinate, medicine SKU, batch expiry date, consumption count, supplier lead time, cost assumption (`INR`), and courier zone is synthetic.
2. **Not Real-World Clinical Validation:** Benchmark MAE/RMSE and alert precision/recall reflect controlled mathematical ledgers and **do not establish real-world hospital forecasting accuracy or clinical safety**.
3. **No Live External Integrations:** MEDGUARD does not connect to live pharmacy ERPs, national drug regulators, courier GPS feeds, SMS OTP gateways, or hospital EHR systems.
4. **Statistical Method Disclosure:** All predictions use transparent, deterministic statistical calculations ($Z=1.65$ safety buffer, sample mean/std dev, linear daily ledger simulation) — **no machine learning model training or calibrated uncertainty estimation is performed**.

---

## H. Defect Register

| ID | Severity | Confirmed Defect | Fix Applied | Regression Test / Verification |
| --- | --- | --- | --- | --- |
| `DEF-01` | **CRITICAL** | Concurrent `review_transfer_request` calls allowed double-approval and breached donor `protected_reserve` via TOCTOU read-modify-write (`[200, 200]`) | Re-checked expiry, staleness, and `protected_reserve` (`safety_stock + ceil(avg*lead)`) and replaced ORM increment with atomic conditional SQL `UPDATE ... WHERE` in `backend/app/services/dispatch_service.py` + subtracted `PENDING_APPROVAL` quantities in `redistribution_service.py` | `test_competing_and_concurrent_transfers_cannot_breach_protected_reserve` (`[200, 409]`, `remaining >= 90`) |
| `DEF-02` | **HIGH** | Auto-redistribution (`requested_quantity=None`) invented a `50`-unit target (`or 50`) for well-stocked `LOW`-risk facilities | Enforced zero-need check returning `transfer_feasible=False`, `target_quantity=0` in `backend/app/services/redistribution_service.py` | `test_redistribution_blocks_unneeded_recipient_when_auto_planned` (`RD03`) |
| `DEF-03` | **HIGH** | Digital Twin `_summarize` dropped residual unmitigated shortage units when partial intervention shifted pair risk to `MODERATE` | Updated `backend/app/services/network_simulation_service.py` to accumulate `max(0, raw_shortage - mitigated)` whenever `raw_shortage > 0` | `test_counterfactual_do_nothing_wins_when_no_shortage_and_partial_digital_twin_conservation` |
| `DEF-04` | **HIGH** | N+1 query bottleneck executed `15,004` (`Stockout`) and `32,382` (`Digital Twin`) queries at 500 facilities (`23.3s`–`48.9s`) | Implemented 5-query `StockoutBatchContext` prefetch (`stockout_service.py`, `network_simulation_service.py`) and bulk 30d consumption prefetch (`expiry_service.py`) | `benchmarks/performance_results.csv` (`9`–`12` SQL queries, `7.6×`–`11.6×` faster) |
| `DEF-05` | **MEDIUM** | Counterfactual `best_strategy` excluded `DO_NOTHING` even at `0.0` shortage days, and short-dated transfers ignored receiver expiry overload | Included `DO_NOTHING` in candidate sorting and added `ELEVATED_EXPIRY_RISK` check in `backend/app/services/counterfactual_service.py` | `test_counterfactual_do_nothing_wins_when_no_shortage_and_partial_digital_twin_conservation` |
| `DEF-06` | **MEDIUM** | Truth Engine scan early-`continue` skipped `STALE_INVENTORY` on `EXPIRY_CONTRADICTION` records; negative transaction on missing record persisted phantom 0-unit row | Removed early `continue` in `truth_engine.py`; deferred `InventoryRecord` insert past negative check in `inventory_service.py`; aligned UTC `now.date()` | `test_truth_engine_no_phantom_record_and_multi_anomaly_combinations` (`TE06`, `RD04`) |

---

## Reproducing Benchmarks & Tests

```powershell
# 1. Run all 33 backend + Milestone 4 regression tests
cd backend
.\.venv\Scripts\pytest.exe -v

# 2. Run all reproducible validation & scale benchmarks (writes CSVs, JSON & SVG charts)
cd ..
backend\.venv\Scripts\python.exe benchmarks\scripts\run_all.py

# 3. Verify frontend production TypeScript & Vite build
cd frontend
cmd /c "npm run build"
```
