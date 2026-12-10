# MEDGUARD Milestone 4.4: Procurement Uncertainty & Stockout Safety Correction Report

> **Synthetic Benchmark & Validity Disclosure:** All datasets, orders, facilities, and counterfactual scenarios evaluated in this milestone are **100% synthetic simulations** executed on isolated SQLite environments. All calculations remain deterministic and statistical (zero machine learning or fabricated probabilities claimed). PostgreSQL runtime execution remains unverified in this workspace (`fe_sendauth` / unset credentials).

---

## 1. Root Causes Identified from Milestone 4.3

Auditing [`stockout_service.py`](../../backend/app/services/stockout_service.py) revealed four structural defects behind the failures surfaced in Milestone 4.3:
1. **Conflation of Unreceived Procurement with Physical Dependability:** Unshipped `ORDERED` vendor POs extended `estimated_days_until_stockout` directly into safe zones, masking physical shelf shortages (`confirmed_stock <= high_horizon`) whenever `supplier_reliability >= 0.88` (causing `0.268` recall on `high_rel x delayed_po` and FNs on PO cancellations / partial fulfillments).
2. **Binary Coupling to Vendor Reputation (`po_fragile`):** Low reliability scores (`< 0.88`) triggered `HIGH` alarms even on on-time `IN_TRANSIT` shipments (`low_rel x ontime_po` FPs), while high reliability scores (`0.96–0.98`) suppressed uncertainty on unconfirmed orders.
3. **Unreconciled Overdue POs & Receipt Conflicts:** `_get_incoming_arrivals` clamped overdue `expected_delivery_at < today` dates with `max(0, day_offset)` — silently crediting stalled overdue POs as guaranteed day-0 arrivals — and ignored `RECEIPT` transactions referencing the same `order_code`, risking double-counting.
4. **Upward-Only Regime Blending:** `RECENT_SHIFT_BLEND` reacted to upward surges (`>= 1.25x`) while ignoring verified sustained reductions (`32/d -> 6/d`), producing persistent overprediction FPs.

---

## 2. Corrections Implemented (No Unrelated Feature Expansion)

### Backend ([`stockout_service.py`](../../backend/app/services/stockout_service.py), [`intelligence.py`](../../backend/app/schemas/intelligence.py))
1. **Strict Two-Layer Runway Separation:**
   - **`confirmed_stock_runway_days`** (`days_until_stockout_without_incoming`): Purely Truth-Engine-verified physical shelf inventory (`0` unreceived POs).
   - **`projected_runway_days`** (`estimated_days_until_stockout`): Reconciled expected arrival timeline adding non-cancelled, non-overdue open incoming quantities.
   - Explicit payload fields: `expected_incoming_quantity`, `expected_arrival_date`, `projected_stock_position`, `incoming_supply_status` (`NONE | EXPECTED | AT_RISK | DISRUPTED`), and `incoming_order_disclosures`.
2. **Order-Receipt Reconciliation (`_reconcile_incoming_pipeline`):**
   - Excludes `CANCELLED` POs cleanly (`0` credit).
   - Reconciles `InventoryTransaction(transaction_type="RECEIPT")` matching `po.order_code` so already-received units are never double-counted (`STATUS_CONFLICT_ALREADY_RECEIVED` / `PARTIAL_FULFILLMENT`).
   - Excludes overdue (`expected_delivery_at < today`) and missing-date POs from guaranteed scheduled arrival credit (`OVERDUE_STALE_DELIVERY` / `MISSING_DELIVERY_INFO`).
   - Computes 4 explicit **exploratory disruption scenarios** (`SCHEDULED_ARRIVAL`, `DELAYED_ARRIVAL`, `PARTIAL_FULFILLMENT`, `CANCELLATION`) labeled strictly as scenarios rather than calibrated probabilities.
3. **Contextual Supplier Reliability & Unshipped `ORDERED` Guard:**
   - Verified `IN_TRANSIT` transfers/dispatches extend safe operational runway while keeping low supplier reliability (`< 0.88`) as a contextual `uncertainty_level = "HIGH"` warning (`MODERATE` rather than automatic critical crisis).
   - Unshipped external `ORDERED` POs cannot mask a physical replenishment hazard when `confirmed + verified_transit` covers `<= high_horizon` — exposing `AT_RISK` and `uncertainty_level = "HIGH"` regardless of vendor reputation score.
4. **Guarded Downward Demand Adaptation (`DOWNWARD_SHIFT_BLEND = 0.70`):**
   - Activates **only** when reporting is complete (`not has_missing_reporting_gap`, `trailing_gap <= 1`, `n >= 14`), inventory is freshly verified (`<= 3d`), all last `5` days are consistently depressed (`<= 0.75 * mean`), and the last `3` days show no upward recovery (`<= 1.20 * recent_7d`), preserving full sensitivity to temporary 3-day dips and post-drop surges.

### Frontend ([`types/api.ts`](../../frontend/src/types/api.ts), [`StatusBadge.tsx`](../../frontend/src/components/ui/StatusBadge.tsx), [`IntelligencePage.tsx`](../../frontend/src/pages/IntelligencePage.tsx), [`FacilityPortalPage.tsx`](../../frontend/src/pages/FacilityPortalPage.tsx))
- Updated Stockout tables, explainer panel, and Facility forecasts using the existing warm beige/ivory/sage/teal system to separate **`CONFIRMED`**, **`EXPECTED`**, and **`AT RISK` / `DISRUPTED`** inventory states alongside `incoming_order_disclosures` and `procurement_scenarios`.

---

## 3. Paired Benchmark Results (`Old M4.3` vs `Corrected M4.4`)

Evaluated on **brand-new, independent synthetic splits** (`M44_CALIBRATION` seed `4401` N=`36`, untouched `M44_HELDOUT` seed `4402` N=`72`; Milestone 4.3 files untouched):

![Old vs Corrected F1 Score](charts/old_vs_corrected_f1_by_category.svg)

![Confirmed vs Projected MAE](charts/confirmed_vs_projected_error.svg)

### Aggregate Paired Comparison (`m44_paired_summary.csv` & `m44_incoming_credit_comparison.csv`)

| Split | Model / Mode | N | Proj MAE | Proj RMSE | Conf MAE | Recall | Precision | F1 | TP / FP / FN / TN |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `M44_CALIBRATION` | `OLD_M43` | 36 | `5.80d` | `7.97d` | `0.72d` | `0.385` | `0.667` | `0.488` | `10 / 5 / 16 / 5` |
| `M44_CALIBRATION` | **`CORRECTED_M44`** | 36 | **`3.67d`** | **`6.39d`** | **`0.53d`** | **`1.000`** | **`0.963`** | **`0.981`** | **`26 / 1 / 0 / 9`** |
| `M44_HELDOUT` | `OLD_M43` | 72 | `5.80d` | `7.98d` | `0.72d` | `0.385` | `0.690` | `0.494` | `20 / 9 / 32 / 11` |
| `M44_HELDOUT` | **`CORRECTED_M44 (Credit Enabled)`** | 72 | **`3.67d`** | **`6.40d`** | **`0.53d`** | **`1.000`** | **`0.963`** | **`0.981`** | **`52 / 2 / 0 / 18`** |
| `M44_HELDOUT` | `INCOMING_CREDIT_DISABLED (exclude_incoming=True)` | 72 | `2.64d` | `5.17d` | `0.53d` | `1.000` | `0.852` | `0.920` | `52 / 9 / 0 / 11` |

*(Held-out uncertainty distribution under `CORRECTED_M44`: `HIGH = 60`, `MODERATE = 4`, `LOW = 8`.)*

### Category-Wise Breakdown on Untouched `M44_HELDOUT` (`m44_category_metrics.csv`)

| Category (`n=8` each) | Old F1 -> New F1 | Old Rec -> New Rec | FN (`Old -> New`) | FP (`Old -> New`) | Proj MAE (`Old -> New`) | Conf MAE (`New`) |
| --- | --- | --- | --- | --- | --- | --- |
| `1_high_rel_delayed_po` | `0.000 -> 1.000` | `0.000 -> 1.000` | `8 -> 0` | `0 -> 0` | `10.00d -> 10.00d` | `0.00d` |
| `2_low_rel_ontime_po` *(0 urgent pos)* | `0.000 -> 0.000` | `0.000 -> 0.000` | `0 -> 0` | **`5 -> 2`** | `0.00d -> 0.00d` | `0.00d` |
| `3_po_cancellation` | `0.000 -> 1.000` | `0.000 -> 1.000` | `4 -> 0` | `0 -> 0` | `6.00d -> 6.00d` | `0.00d` |
| `4_partial_and_conflict` | `0.667 -> 1.000` | `0.500 -> 1.000` | `4 -> 0` | `0 -> 0` | `7.50d -> 0.00d` | `0.00d` |
| `5_overdue_stale_po` | `0.000 -> 1.000` | `0.000 -> 1.000` | `8 -> 0` | `0 -> 0` | `10.00d -> 0.00d` | `0.00d` |
| `6_multiple_incoming` | `1.000 -> 1.000` | `1.000 -> 1.000` | `0 -> 0` | `0 -> 0` | `0.00d -> 0.00d` | `0.00d` |
| `7_reporting_outage` | `1.000 -> 1.000` | `1.000 -> 1.000` | `0 -> 0` | `0 -> 0` | `0.00d -> 0.00d` | `0.00d` |
| `8_demand_reduction_and_recovery` | `0.667 -> 1.000` | `1.000 -> 1.000` | `0 -> 0` | **`4 -> 0`** | `5.55d -> 3.90d` | `3.90d` |
| `9_combined_disruption` | `0.000 -> 1.000` | `0.000 -> 1.000` | `8 -> 0` | `0 -> 0` | `13.16d -> 13.16d` | `0.90d` |

---

## 4. Remaining False Positives, False Negatives & Safety Assessment

- **Remaining False Negatives on `M44_HELDOUT` (`0 / 52`):** Zero urgent stockouts missed across delayed high-reliability suppliers, cancellations, partial/conflicting receipts, overdue POs, reporting outages, temporary 3-day dips, post-drop rebounds, and combined disruptions. Note: unannounced post-$t_0$ demand shocks occurring on well-stocked clinics (`> 14d` runway) remain fundamentally unpredictable prior to consumption occurrence.
- **Remaining False Positives on `M44_HELDOUT` (`2 / 20`):** Both occur in `2_low_rel_ontime_po` where physical shelf cover is `4d` (`<= 6.0d`) and an external `ORDERED` PO has **not yet shipped** (`sub_lo == 2`), happening post-hoc to arrive on time on day `2`. MEDGUARD intentionally classifies unshipped `<= 6d` shelf buffers as `HIGH` (`AT_RISK`) so clinics do not gamble physical stockouts on unconfirmed orders — reducing FPs from `5 -> 2` (`IN_TRANSIT` & buffered cases cleared) without relying on blind incoming-order exclusion (`exclude_incoming=True`, `9` FPs).
- **Operational Safety Outcome:** Confirming **Confirmed-Stock Runway (`0.53d` MAE)** separately from **Projected Runway** ensures administrators see exact shelf exhaustion deadlines alongside explicit procurement uncertainty rather than mistaking open paper POs for physical stock.

---

## 5. Verification & Reproducibility

- **Backend Automated Tests (`pytest -v`):** **`47 / 47 passed`** (`0` failures, `0` skipped; includes `3` comprehensive suites in [`test_milestone4_4_safety.py`](../../backend/tests/test_milestone4_4_safety.py)).
- **Frontend Build (`npm run build`):** `tsc --noEmit && vite build` passed (`✓ built in 19.16s`).
- **PostgreSQL:** Still unverified/blocked locally (`fe_sendauth`); all runtime tests verified on SQLite only.

```powershell
# Reproduce Milestone 4.4 benchmark outputs & SVG charts:
cd c:\Users\USER\Downloads\medgaurd
.\backend\.venv\Scripts\python.exe benchmarks\milestone_4_4\scripts\run_m44_benchmarks.py

# Run complete backend test suite:
cd backend
.\.venv\Scripts\pytest.exe -v

# Verify frontend production build:
cd ..\frontend
cmd /c "npm run build"
```
