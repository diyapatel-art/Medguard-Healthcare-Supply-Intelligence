# MEDGUARD — Milestone 4.3 Benchmark Robustness & Generalization Report

> **Synthetic Benchmark & Validity Notice:** All scenarios evaluated here (`864` factorial ledgers, `39` unseen multi-seed stress cases, `65` metamorphic invariant checks, and `20` counterfactual sweeps) are **100% synthetic simulations** executed on isolated SQLite databases. Benchmark metrics measure behavior of deterministic rules on modeled ledgers and **do not establish real-world hospital forecast accuracy or clinical efficacy**. Original Milestones 4, 4.1, and 4.2 files were preserved untouched.

---

## 1. Breaking Supplier-Delay Confounding (Factorial Evaluation)

To test Milestone 4.2's finding that all `5_supplier_delay` scenarios in Milestone 4.1 had `supplier_reliability_score < 0.85`, we executed an orthogonal `864`-scenario factorial benchmark across two independent seeds (`FACTORIAL_AUDIT` seed `4301` = `432`, held-out `FACTORIAL_UNTOUCHED` seed `4302` = `432`) varying 5 factors independently (`factorial_scenario_results.csv`, `factorial_cell_summary.csv`):
- Supplier reliability: `high (0.96)`, `medium (0.85)`, `low (0.65)`.
- Actual delivery delay: `none (0d)`, `moderate (+3d)`, `severe (+7d)`.
- Demand pattern: `stable`, `intermittent`, `rising`, `volatile`.
- Inventory reporting: `complete (1d)`, `delayed (8d sync / 4d tail gap)`, `missing (12d blackout)`.
- Incoming orders: `none`, `scheduled`, `delayed`, `partially_fulfilled (35%)`.

![Factorial PO Reliability vs Delay Recall](charts/factorial_rel_delay_recall.svg)

| Held-Out Factorial Segment (`FACTORIAL_UNTOUCHED`) | N | MAE (d) | RMSE (d) | Recall | Precision | Specificity | F1 | TP / FP / FN / TN |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **Overall Factorial (`ALL`)** | 432 | `9.47` | `12.87` | `0.693` | `0.659` | `0.754` | `0.676` | `122 / 63 / 54 / 193` |
| **`high_rel (0.96) x ontime_po (+0d)`** | 24 | `10.34` | `13.83` | `0.000` *(0 pos)* | `0.000` | `0.750` | `0.000` | `0 / 6 / 0 / 18` |
| **`high_rel (0.96) x delayed_po (+3/+4/+7d)`** | 84 | `11.69` | `14.61` | **`0.268`** | `0.611` | `0.837` | `0.373` | **`11 / 7 / 30 / 36`** |
| **`low_rel (0.65) x ontime_po (+0d)`** | 24 | `9.63` | `12.52` | `0.000` *(0 pos)* | `0.000` | **`0.500`** | `0.000` | `0 / 12 / 0 / 12` |
| **`low_rel (0.65) x severe_delay_po (+7d)`** | 36 | `11.58` | `14.45` | **`0.833`** | `0.833` | `0.833` | `0.833` | **`15 / 3 / 3 / 15`** |
| `reporting_regime = complete` vs `missing` | 144 / 144 | `6.12` -> `11.69` | `8.05` -> `15.67` | `0.817` -> `0.593` | `0.831` -> `0.556` | `0.881` -> `0.671` | `0.824` -> `0.574` | — |

### Does Supplier-Delay Performance Survive Removal of Confounding?
**Partially — and critically exposed as threshold-coupled.** Once reliability score is decoupled from actual transit delay:
1. On `low_rel (0.65) x severe_delay_po` (the regime mirroring Milestone 4.1), recall remains high (`0.833`).
2. When a **high-reliability supplier (`0.96`) experiences an unexpected delay (`high_rel x delayed_po`)**, `po_fragile` does **not** fire (`0.96 >= 0.88`), causing **recall to collapse to `0.268` (`30` false negatives out of `41` urgent shortages)**.
3. Conversely, when a **low-reliability supplier (`0.65`) delivers on time (`low_rel x ontime_po`)**, `po_fragile` over-triggers **`12 / 24` false alarms (`specificity 0.500`)** across buffered partial/scheduled deliveries.
4. Thus, Milestone 4.1's `100%` `5_supplier_delay` recall depended directly on suppliers carrying `< 0.88` metadata scores, not on predicting delays independently of vendor metadata.

---

## 2. Controlled Single-Signal Ablations (`ablation_results.csv`)

![Controlled Ablation F1 Comparison](charts/ablation_f1_comparison.svg)

| Ablation Condition (Signal Stripped) | Dataset | MAE (d) [Δ] | Recall [Δ] | Precision [Δ] | F1 [Δ] | TP / FP / FN / TN |
| --- | --- | --- | --- | --- | --- | --- |
| **`FULL_M42`** | `M41_FINAL_TEST (40)` | `1.74` | `0.800` | `1.000` | `0.889` | `20 / 0 / 5 / 15` |
| `NO_SUPPLIER_RELIABILITY` | `M41_FINAL_TEST (40)` | `1.74` (`+0.00`) | `0.720` (`-0.080`) | `1.000` (`0.000`) | `0.837` (`-0.052`) | `18 / 0 / 7 / 15` |
| `NO_RECENT_TREND` | `M41_FINAL_TEST (40)` | `1.93` (`+0.19`) | `0.720` (`-0.080`) | `1.000` (`0.000`) | `0.837` (`-0.052`) | `18 / 0 / 7 / 15` |
| `NO_LEAD_UNCERTAINTY_SLACK` | `M41_FINAL_TEST (40)` | `1.74` (`+0.00`) | **`0.560` (`-0.240`)** | `1.000` (`0.000`) | `0.718` (`-0.171`) | `14 / 0 / 11 / 15` |
| `NO_INCOMING_ORDERS` | `M41_FINAL_TEST (40)` | `2.51` (`+0.77`) | `0.800` (`0.000`) | `0.909` (`-0.091`) | `0.851` (`-0.038`) | `20 / 2 / 5 / 13` |
| **`FULL_M42`** | `FACTORIAL_UNTOUCHED (432)` | `9.47` | `0.693` | `0.659` | `0.676` | `122 / 63 / 54 / 193` |
| `NO_SUPPLIER_RELIABILITY` | `FACTORIAL_UNTOUCHED (432)` | `9.47` (`+0.00`) | **`0.426` (`-0.267`)** | `0.595` (`-0.064`) | **`0.497` (`-0.179`)** | `75 / 51 / 101 / 205` |
| `NO_RECENT_TREND` | `FACTORIAL_UNTOUCHED (432)` | `10.15` (`+0.68`) | `0.648` (`-0.045`) | `0.644` (`-0.015`) | `0.646` (`-0.030`) | `114 / 63 / 62 / 193` |
| `NO_LEAD_UNCERTAINTY_SLACK` | `FACTORIAL_UNTOUCHED (432)` | `9.47` (`+0.00`) | **`0.466` (`-0.227`)** | `0.656` (`-0.003`) | `0.545` (`-0.131`) | `82 / 43 / 94 / 213` |
| `NO_REPORTING_GUARD` | `FACTORIAL_UNTOUCHED (432)` | **`13.68` (`+4.21`)** | `0.625` (`-0.068`) | `0.815` (`+0.156`) | `0.707` (`+0.031`) | `110 / 25 / 66 / 231` |
| `NO_INCOMING_ORDERS` | `FACTORIAL_UNTOUCHED (432)` | **`6.05` (`-3.42`)** | **`0.830` (`+0.137`)** | `0.676` (`+0.017`) | **`0.745` (`+0.069`)** | `146 / 70 / 30 / 186` |

### Which Signals Genuinely Improve Predictions (vs Double-Edged Effects)?
1. **Lead-Time Slack + Statistical Safety Buffer (`+2.0d` + $Z \sigma \sqrt{L}$):** Consistently essential on BOTH datasets (`-0.240` recall on `FINAL_TEST`, `-0.227` on `FACTORIAL_UNTOUCHED`).
2. **Recent 7-Day Surge Blending (`RECENT_SHIFT_BLEND`):** Consistently improves BOTH MAE (`+0.19d` and `+0.68d` error if removed) and recall (`-0.080` and `-0.045` if removed).
3. **M4.2 Reporting Reliability Guard (`NO_REPORTING_GUARD`):** Essential for runway estimation (`+4.21d` MAE and `+7.11d` RMSE explosion when stripped) and recall (`-0.068`). Stripping it lowers `FP` on `intermittent` / non-urgent delayed rows (`prec +0.156`) solely because naive zero-padding underestimates consumption!
4. **Supplier Reliability Flag (`po_fragile`):** Drives recall whenever reliability scores warn of risk (`-0.267` recall on factorial), but trades off `12` extra `FP`s on on-time deliveries.
5. **Scheduled Incoming Orders (`NO_INCOMING_ORDERS` — Crucial Double-Edged Finding):** On clean on-time `FINAL_TEST`, trusting incoming orders lowers MAE (`2.51d -> 1.74d`) and prevents `2` false alarms (`F1 +0.038`). However, on the hostile factorial grid (`~58%` delayed or partially fulfilled POs), trusting unarrived POs **worsened MAE (`6.05d -> 9.47d`, `+3.42d`) and dropped recall (`0.830 -> 0.693`)** because every optimistic PO credit hides shelf-only shortage risk!

---

## 3. Unseen Stress Suite (`stress_test_results.csv`, `N = 39` across 3 seeds)

![Unseen Stress Suite Outcomes](charts/stress_suite_accuracy.svg)

Across `39` hostile adversarial & boundary ledgers (`STRESS_SEEDS = [4311, 4312, 4313]`):
- **Aggregate Stress Metrics (`N=39`, comparable `36`):** `MAE = 4.61d`, `RMSE = 6.65d`, `TP = 15`, `FP = 3`, `FN = 21`, `TN = 0`, `Precision = 0.833`, `Recall = 0.417`.
- **Handled Cleanly (`100%` accurate `TP` across all 3 seeds):** Extreme demand volatility (`CV > 0.90`, err `1.0–1.7d`), repeated weekly spikes (err `0.7d`), 35-day stale verification (`0` confirmed units, `CRITICAL` `0.0d` error), conflicting valid+invalid batches (`500u` excluded, `60u` `CRITICAL` `0.0d`), and exact `6.0d` (`lt+2.0d`) boundary (`0.0d`).
- **False Positives Confirmed (`3/3` seeds):** `abrupt_demand_reduction` (`32/d -> 6/d` last 7d, true runway `15.0d`) predicted `3.5d HIGH` (`25.93/d`, err `11.5d`) because `RECENT_SHIFT_BLEND` applies asymmetrically to upward surges only (deliberate conservative bias, documented as trade-off).
- **Scenarios Still Producing Dangerous False Negatives (`FN = 21` across 7 archetypes x 3 seeds):**
  1. **Post-$t_0$ PO cancellation (`supplier_cancellation`, `0.95` rel -> `FN` x3, err `10.0–11.8d`):** Cannot be seen at $t_0$ if reliability score is falsely optimistic.
  2. **Partial procurement fulfillment (`partial_procurement_fulfillment`, `60/200u` delivered -> `FN` x3, err `7.0d`):** Full `200u` PO credited at $t_0$.
  3. **Incorrect vendor metadata (`lying_reliability_meta`, score `0.98` slips `+7d` -> `FN` x3, err `10.0d`):** High-score vendor bypasses `po_fragile`.
  4. **Simultaneous outage + unobserved post-outage surge (`outage_plus_spike` -> `FN` x3, err `3.0d`):** Correctly blocked zero-padding (`20.0/d` kept, `REPORTING_GAP`, `HIGH` uncertainty), yet unseen `35/d` spike shortened runway from `7.0d` (`MODERATE`) to `4.0d`.
  5. **Coupled slow lead + ramp (`multi_shortage_slow_lead`, `days_without_incoming = 6.6d > 6.0d` -> `FN` x3, err `10.8d`):** Barely missed `po_fragile` shelf cutoff (`<= 6.0d`), trusting `d=4` PO that slipped to `d=8`.
  6. **Threshold gap (`boundary_just_above_6_5d` -> `FN` x3, err `0.0d`):** Exact `6.5d` forecast fell between `HIGH` (`<= 6.0d`) and ground-truth (`<= 7.0d`).
  7. **2-day cold start (`cold_start_2day_boundary` -> `FN` x3):** Intentionally classified `INSUFFICIENT_DATA` (`HIGH` uncertainty) rather than silent `LOW`.

---

## 4. Metamorphic Invariants (`metamorphic_test_results.csv`)

Executed **`65` metamorphic checks** across `MR1..MR8` (`65 / 65 passed, 0 failed`):
- **`MR1_STOCK_UP` (`12/12 PASS`):** Adding `+80` confirmed units never shortened predicted runway or worsened risk tier.
- **`MR2_DEMAND_UP` (`12/12 PASS`):** Scaling demand `1.6x` never lengthened runway or lowered risk tier.
- **`MR3_DELAY_PO` (`10/10 PASS`):** Pushing expected PO delivery `+5d` never improved forecast (`15.9d -> 2.0d` on `PHC-EAST:AMX`) or lowered risk.
- **`MR4_STALE_NEVER_INCREASES` (`12/12 PASS`):** Setting `last_verified_at` to `-35d` drove `confirmed_transferable == 0` across all tested pairs.
- **`MR5_REMOVE_HISTORY` (`10/10 PASS`):** Reducing history below `3` days forced `risk in {INSUFFICIENT_DATA, CRITICAL}` and `uncertainty = HIGH`.
- **`MR6_COST_MONOTONICITY` (`4/4 PASS`):** Scaling `transfer_cost_multiplier` `3x` monotonically lowered `REDISTRIBUTE` decision score without altering Stage-1 feasibility.
- **`MR7_FEASIBILITY_WEIGHT_INVARIANCE` (`4/4 PASS`):** Raising `shortage_day_weight_inr = 100,000` never unlocked Stage-1 infeasible transfers (`PHC-EAST:INS` cold-chain and `DH-NORTH:AMX` zero-need stayed blocked).
- **`MR8_NONLINEAR_CV_THRESHOLD_DOC` (`1/1 PASS`):** Mean-preserving variance bump crossing `CV = 0.35` (`0.051 -> 0.726`) expanded `effective_safety_stock` monotonically (`150 >= 150`, buffer `+1.0d` threshold jump documented).

---

## 5. Counterfactual Stress Sweep (`counterfactual_stress_results.csv`, `N = 20`)

Every tested axis maintained strict separation between measured INR spend and configurable decision-index score:
- **Criticality (`PCM 30u`):** `DO_NOTHING` (`INR 0`) at `LOW_PRIORITY`/`STANDARD_ESSENTIAL`, flagging `assumption_sensitive=True` at `ESSENTIAL_ACUTE` and flipping cleanly to `REDISTRIBUTE` (`INR 501`, `net_ref +489`) under `CRITICAL_LIFE_SAVING`.
- **Transfer Cost (`0.25x -> 15.0x` on `AMX`):** Holds `REDISTRIBUTE` through `3.0x` (`INR 1,433.0`) and switches smoothly to `PROCURE` (`INR 1,910.5`) at `8.0x`/`15.0x`.
- **Demand Surge (`0.5x -> 3.5x` on `AMX`):** Transitions `REDISTRIBUTE` (`1.0x`) -> `HYBRID` (`2.0x–3.5x`) cleanly.
- **Safety-Stock Protection Under Extreme Weight (`W = 50,000 INR/day`):** With donor surplus zeroed down to safety stock (`surplus = 0`), `REDISTRIBUTE` remains strictly **blocked (`feasible = False`)**, selecting `PROCURE` without eroding donor reserves.

---

## 6. Verification & What Remains Unverified

- **Backend Automated Test Suite:** `cd backend; .\.venv\Scripts\pytest.exe -v` -> **`44 passed, 4 warnings in 38.59s`** (includes `3` new regression tests in [`test_milestone4_3_robustness.py`](../../backend/tests/test_milestone4_3_robustness.py), `0` failures, `0` skipped).
- **Frontend Production Build:** `cd frontend; cmd /c "npm run build"` (`tsc --noEmit && vite build`) -> **passed (`✓ built in 23.88s`)**.
- **Unverified / Blocked:** Live PostgreSQL server execution (blocked by password prompt `fe_sendauth`, unset `MEDGUARD_DATABASE_URL`, stopped Docker daemon as documented in [`postgresql_status.json`](../milestone_4_2/postgresql_status.json)), real hospital telemetry / multi-year epidemiological shifts, and post-$t_0$ supplier compliance behavior.

---

## 7. Final Verdict — Three-Tier Distinction

| Layer | Verdict | Evidence Summary |
| --- | --- | --- |
| **1. Software Correctness** | **VERIFIED (Strong on SQLite)** | `44/44` backend pytest passing, `65/65` metamorphic invariants holding, Truth Engine exclusion & Stage-1 reserve blocks inviolate even under `W = 100,000 INR/day`, frontend `tsc`+Vite build green (`3141` modules). PostgreSQL server execution remains unverified. |
| **2. Synthetic Benchmark Performance** | **VERIFIED WITH CLEAR FAILURE MODES** | Performs well on logged stationary, periodic, ramp, and stale/conflicted cases (`FINAL_TEST Recall 0.800, Precision 1.000`). Breaking supplier-delay confounding reveals recall drops to `0.268` on unannounced delays from high-reliability vendors, naive incoming-PO credit worsens factorial MAE (`6.05 -> 9.47d`), and unseen cancellations/partial POs cause `FN=21/39` under adversarial stress. |
| **3. Real-World Validity** | **NOT ESTABLISHED** | No real hospital inventory, procurement fulfillment feed, clinical acuity weights, or live courier telemetry has been connected or validated; MEDGUARD must be presented strictly as an **explainable, safety-gated decision-support prototype**, never as a calibrated real-world predictive or autonomous clinical system. |
