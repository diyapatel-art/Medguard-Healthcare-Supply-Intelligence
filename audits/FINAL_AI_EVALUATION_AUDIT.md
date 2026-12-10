# MEDGUARD — Final Independent AI Evaluator Audit

> **Evaluator Scope & Independence Statement:** This audit independently inspected source files, database models, Alembic migrations, security middleware, frontend components, CSS tokens, and benchmark artifacts in `c:\Users\USER\Downloads\medgaurd`. No application files were modified during the audit. Live PostgreSQL server execution remains **unverified** (password auth blocker), and live browser DOM inspection at `1440px/768px/390px/360px` was **not re-executed after Milestone 4.4 UI changes** (`playwright` is absent in `backend/.venv`; earlier screenshots predate Milestone 4.4).

---

## Executive Scorecard (Six Evaluation Criteria)

| # | Criterion | Classification | Evidence Basis Summary |
| --- | --- | --- | --- |
| 1 | **Code Quality** | **PARTIALLY VERIFIED** | Clean FastAPI/service modularization, Argon2id/HMAC crypto helpers, and atomic conditional SQL on transfer reservations & courier claims. Penalized by truth-issue resolution bypassing reservation/admin guards, cancelled PO supplier lookup bug in batch context, and unpaginated queries. |
| 2 | **Security** | **PARTIALLY VERIFIED** | Solid backend RBAC (`require_roles`, `assert_facility_scope`), Argon2id hashing, encrypted handover OTPs, and courier PII scrubbing pre-acceptance. Penalized by self-service `FACILITY_STAFF` resolution of unexplained stock jumps, global cross-facility batch listing/uniqueness collision, non-atomic OTP attempt counter on SQLite, and stateless 8-hour JWTs without logout revocation. |
| 3 | **Efficiency** | **PARTIALLY VERIFIED** | Prefetched `StockoutBatchContext` keeps `/stockout-predictions` at `11` SQL queries (`56.78 ms`) and `/simulations/network` at `14` queries (`31.61 ms`); Vite lazy-loads Three.js (`vendor-three` `233.30 kB` gzip). Penalized by `O(N)` N+1 query loops in redistribution (`23` SQL on 5 facilities) & counterfactuals (`39` SQL), unbounded list endpoints, and continuous `frameloop="always"` idle rendering when routes animate. |
| 4 | **Testing** | **PARTIALLY VERIFIED** | `47 / 47` backend pytest tests pass (`37.49 s`), `npm run build` (`tsc --noEmit && vite build`) passes (`17.05 s`), and deterministic M4.4 scripts reproduce exact CSV outputs. Penalized by severe template duplication (`17` unique patterns across `72` `M44_HELDOUT` rows) & class imbalance inflating `100%` M4.4 recall, and `UNVERIFIED` PostgreSQL execution. |
| 5 | **Accessibility** | **PARTIALLY VERIFIED** | Native `<dialog>.showModal()`, skip link, `prefers-reduced-motion`, 2D OpenStreetMap fallback, and Recharts overflow guards exist. Penalized by `--text-muted` failing WCAG AA `4.5:1` on cream/muted backgrounds (`4.36:1` / `4.02:1`), tabbable hidden offscreen `.sidebar` on `<= 960px`, duplicate `<h1>` in `ModalDialog`, `aria-invalid` absent on all forms, and no post-M4.4 browser pass. |
| 6 | **Problem Statement Alignment** | **VERIFIED** *(with clinical prototype disclaimer)* | Truth Engine, Expiry/FEFO, Redistribution reserve protection, Counterfactual comparison, Digital Twin shocks, OTP courier dispatch, and M4.4 confirmed-vs-projected supply separation directly implement core decision-support workflows with zero fake external integrations or decorative AI chatbots. |

---

## Phase 1: Verification of Milestone 4.4 Claims & Benchmark Integrity

### Verified Software Properties (Direct Code Inspection + Re-executed Tests)
1. **Confirmed vs. Projected Separation ([`stockout_service.py`](../backend/app/services/stockout_service.py#L618-L830)):** Verified — `confirmed_stock_runway_days` (`days_until_stockout_without_incoming`) passes `arrivals_by_day={}` over Truth-Engine-verified `confirmed_stock` only; `projected_runway_days` uses reconciled non-cancelled, non-overdue arrivals.
2. **Receipt Reconciliation, Cancellations, Overdue Orders, Scenarios (`_reconcile_incoming_pipeline`):** Verified — `CANCELLED` yields `0` units; `RECEIPT` transactions matching `po.order_code` deduct `received_qty` (`STATUS_CONFLICT_ALREADY_RECEIVED` when residual is `0`); `day_offset < 0` (`OVERDUE_STALE_DELIVERY`) is excluded from day-0 arrival credit; 4 exploratory scenarios (`SCHEDULED_ARRIVAL`, `DELAYED_ARRIVAL`, `PARTIAL_FULFILLMENT`, `CANCELLATION`) are explicitly labeled scenarios, never calibrated probabilities.
3. **Demand Reduction Rebound Preservation:** Verified (`test_demand_reduction_vs_temporary_dip_recovery_and_upward_surge` passes) — 3-day temporary dips fail `max(series[-5:]) <= 0.75 * mean_val`, preserving fast upward reactivity.
4. **Reproducibility:** Independent CSV recomputation on [`m44_scenario_results.csv`](../benchmarks/milestone_4_4/m44_scenario_results.csv) and clean script re-execution matched `m44_paired_summary.csv` byte-for-byte (`M44_HELDOUT`: `TP=52, FP=2, FN=0, TN=18, Rec=1.000, Prec=0.963, F1=0.981, ProjMAE=3.67d, ConfMAE=0.53d`).

### Independent Evaluator Findings on Milestone 4.4

#### `[HIGH] EVA-01: M4.4 "100% Held-Out Recall" Inflated by Structural Template Repetition & Selection Bias`
- **Criterion:** Testing / Problem Alignment
- **Location:** [`benchmarks/milestone_4_4/scripts/run_m44_benchmarks.py#L201-L393`](../benchmarks/milestone_4_4/scripts/run_m44_benchmarks.py#L201-L393); [`benchmarks/milestone_4_4/m44_scenario_results.csv`](../benchmarks/milestone_4_4/m44_scenario_results.csv)
- **Evidence:** Inspecting `M44_HELDOUT` (`N = 72`) directly showed only **`17` unique scenario signatures** across all `72` rows (`1_high_rel_delayed_po`, `5_overdue_stale_po`, `7_reporting_outage`, and `9_combined_disruption` each clone `1` exact structural ratio `8` times differing only by `rate = rng.randint(15, 22)`). Furthermore, `52 / 72` (`72.2%`) cases are positive urgent outcomes (`0` negative controls in categories `1, 4, 5, 7, 9`; `0` positive cases in `2_low_rel_ontime_po`). When we independently cross-tested M4.4's live code against Milestone 4.3's balanced `FACTORIAL_UNTOUCHED` (`N = 432`), actual performance was **`Recall = 0.830`, `Precision = 0.676` (`FP = 70`), `F1 = 0.745`** (`high_rel_x_delayed_po` `Recall = 0.829`, `low_rel_x_ontime_po` `Specificity = 0.500` with `12 / 24` FPs), and on M4.1 `FINAL_TEST` (`N = 40`) remained **`Recall = 0.800, Precision = 1.000` (`FN = 5`)**.
- **Risk Assessment Note on `2` FPs:** In `M44_HELDOUT`, `2_low_rel_ontime_po` counts `2` intentional `AT_RISK` shelf contingency alerts (`4d` shelf awaiting unshipped `ORDERED` POs that arrived post-hoc at day `2`) as stockout `FP`s under binary scoring — reflecting safety-vs-precision tension rather than a bug, whereas M4.4's report overstated generalization by omitting M4.3 cross-revalidation.
- **Evaluator Penalty:** Claiming `100%` recall without disclosing `17`-template replication and the `0.676` precision / `0.500` on-time specificity on M4.3's balanced grid would be flagged as benchmark cherry-picking.
- **Recommended Correction:** Deduplicate template replicates (`1` unique structural archetype per parameter vector), balance positive/negative controls inside every category, and report M4.1 `FINAL_TEST` + M4.3 `FACTORIAL_UNTOUCHED` alongside M4.4.

---

## Phases 2 & 3: Code Quality & Defensive Application Security Defects

#### `[HIGH] EVA-02: Facility Staff Can Self-Resolve Quarantined Jumps & Corrupt Transfer Reservations`
- **Criteria:** Security & Code Quality
- **Location:** [`backend/app/services/truth_engine.py#L396-L427`](../backend/app/services/truth_engine.py#L396-L427); [`backend/app/api/routes/truth_engine.py#L102-L131`](../backend/app/api/routes/truth_engine.py#L102-L131); [`backend/app/services/inventory_service.py#L384-L398`](../backend/app/services/inventory_service.py#L384-L398)
- **Evidence:**
  1. `resolve_validation_issue` overwrites `record.quantity_on_hand = corrected_quantity` (`L405`) without validating `corrected_quantity >= record.reserved_quantity`, allowing a staff user with active approved transfers (`reserved_quantity = 50`) to set `quantity_on_hand = 10` (`409` settlement failure during handover).
  2. Both `POST /api/v1/truth-engine/issues/{issue_id}/resolve` (`L106`) and `POST /api/v1/inventory/{record_id}/verify` (`verify_inventory_record` `L384-L398`) allow `FACILITY_STAFF` alone to resolve `UNUSUAL_STOCK_JUMP` quarantines and flip `is_transferable_confirmed = True`, bypassing independent admin review or receipt documentation.
- **Evaluator Penalty:** Weak separation of duties and broken reservation invariant.
- **Recommended Correction:** Require `RoleName.ADMIN` approval (or verified receipt transaction) to clear `UNUSUAL_STOCK_JUMP` issues, and guard `corrected_quantity >= record.reserved_quantity` in `resolve_validation_issue`.

#### `[MEDIUM] EVA-03: Cross-Facility Batch Enumeration & Global Batch Number Collision`
- **Criteria:** Security (Facility Isolation / IDOR) & Code Quality
- **Location:** [`backend/app/api/routes/inventory.py#L94-L103`](../backend/app/api/routes/inventory.py#L94-L103); [`backend/app/services/inventory_service.py#L53-L63`](../backend/app/services/inventory_service.py#L53-L63)
- **Evidence:** `GET /api/v1/inventory/batches` applies zero `facility_id` scoping for `FACILITY_STAFF`, exposing all batch numbers, supplier IDs, and invalidation notes across the network. Simultaneously, `register_batch` enforces global `(medicine_id, batch_number)` uniqueness (`409 Conflict`), allowing Facility A to block Facility B from registering legitimate stock from the same shared manufacturer batch.
- **Evaluator Penalty:** Cross-tenant operational collision and minor information leakage.
- **Recommended Correction:** Filter `/inventory/batches` to batches present in the staff member's `InventoryRecord`s (plus catalog-only admins), or scope/reuse existing valid batches safely without cross-facility `409` blocking.

#### `[MEDIUM] EVA-04: Non-Atomic `otp_attempts` Increment & Missing JWT Revocation`
- **Criteria:** Security & Race Conditions
- **Location:** [`backend/app/services/dispatch_service.py#L811-L822`](../backend/app/services/dispatch_service.py#L811-L822), [`#L876-L897`](../backend/app/services/dispatch_service.py#L876-L897); [`backend/app/core/rbac.py#L45-L66`](../backend/app/core/rbac.py#L45-L66)
- **Evidence:** `confirm_delivery_with_otp` increments `job.otp_attempts += 1` via Python ORM read-modify-write after `SELECT ... WITH FOR UPDATE` (`L821`). Because SQLite ignores `WITH FOR UPDATE`, concurrent brute-force OTP guesses read stale `otp_attempts` before commit. Additionally, JWT access tokens carry no `jti` blacklist or user `token_version`; signing out in the frontend only drops `sessionStorage`, leaving tokens valid for up to `access_token_expire_minutes = 480` minutes.
- **Evaluator Penalty:** Potential brute-force race under SQLite and non-revocable sessions.
- **Recommended Correction:** Use atomic conditional `UPDATE delivery_jobs SET otp_attempts = otp_attempts + 1 WHERE id = :id AND otp_attempts < :max` (as done in `accept_delivery_offer`), and add `token_version` or short-lived refresh tokens with revocation on logout.

#### `[MEDIUM] EVA-05: Cancelled PO Supplier Metadata Leakage in Batch Context`
- **Criterion:** Code Quality (Batch vs Single-Pair Parity)
- **Location:** [`backend/app/services/stockout_service.py#L99-L110`](../backend/app/services/stockout_service.py#L99-L110) & [`#L512-L526`](../backend/app/services/stockout_service.py#L512-L526)
- **Evidence:** `build_stockout_batch_context` queries `ProcurementOrder.status.in_(["ORDERED", "IN_TRANSIT", "PARTIALLY_FULFILLED", "CANCELLED"])` ordered by `expected_delivery_at.asc()`. Then `predict_facility_medicine_stockout` sets `pair_pos[0].supplier_id` from that unfiltered list (`L514`), whereas `_resolve_supplier_lead_time_and_reliability` queries only `["ORDERED", "IN_TRANSIT"]` (missing `PARTIALLY_FULFILLED`, excluding `CANCELLED`). A cancelled historical PO with an earlier date silently overrides the active supplier's lead time and reliability score in network sweeps!
- **Evaluator Penalty:** Batch-path vs single-item-path divergence defect.
- **Recommended Correction:** Filter `active_pos = [po for po in pair_pos if po.status in ("ORDERED", "IN_TRANSIT", "PARTIALLY_FULFILLED")]` uniformly in both batch and single-pair paths.

#### `[MEDIUM] EVA-06: Alembic Migration Lacks `server_default` on `NOT NULL` Columns`
- **Criteria:** Code Quality & Database Portability
- **Location:** [`backend/alembic/versions/1e24a3a5371b_milestone2_logistics_fields.py#L24-L25`](../backend/alembic/versions/1e24a3a5371b_milestone2_logistics_fields.py#L24-L25)
- **Evidence:** Adds `rejected_courier_ids_json` and `reassignment_count` as `nullable=False` without `server_default`, which fails on non-empty PostgreSQL `delivery_jobs` tables during `alembic upgrade`. Also `RateLimitMiddleware` (`rate_limit.py#L17,L27`) uses `request.client.host` (collapsing reverse-proxied users into one bucket) and never prunes expired IP keys from `_buckets`.
- **Evaluator Penalty:** Migration failure risk on populated production PostgreSQL schemas; unbounded rate-limit memory map.

---

## Phase 4: Efficiency & Measured Profiling

Direct `sqlalchemy.event` profiling against the seeded synthetic database (`5` facilities, `8` medicines) + Vite production build analysis:

| Endpoint / Artifact | Measured SQL Queries | Measured Latency / Size | Audit Observation |
| --- | --- | --- | --- |
| `GET /api/v1/intelligence/stockout-predictions` | `11` | `56.78 ms` | Constant `O(1)` query count via 6-query `StockoutBatchContext` |
| `POST /api/v1/simulations/network` (`DEMAND_SPIKE`) | `14` | `31.61 ms` | Constant `O(1)` query count via `StockoutBatchContext` |
| `GET /api/v1/intelligence/expiry-risks` | `4` | `18.37 ms` | Bulk 30d consumption prefetch avoids N+1 loops |
| `GET /api/v1/intelligence/redistribution-options` | **`23`** | `37.93 ms` | **Loops per candidate facility** without shared batch prefetch (`O(N)` scaling bottleneck) |
| `POST /api/v1/intelligence/counterfactual-decisions` | **`39`** | `36.76 ms` | Calls unbatched `evaluate_redistribution_options` + per-record queries |
| `GET /api/v1/inventory`, `/transfers`, `/issues` | `2` each | `15.53–16.65 ms` | Efficient eager joins, **but unbounded `SELECT` (no `limit`/`offset` pagination)** |
| Vite Build (`npm run build`, `3141` modules) | — | `index.js 313.22 kB` (`83.59 kB` gz), `vendor-charts 397.49 kB`, `vendor-three 863.74 kB` (`233.30 kB` gz) | `SupplyNetwork3D` lazy-loads Three.js; however `NetworkSceneCanvas.tsx#L215` runs `frameloop="always"` whenever non-disrupted routes exist (`IntersectionObserver` idle pause absent) |

#### `[MEDIUM] EVA-07: N+1 Queries in Redistribution & Unbounded List Endpoints`
- **Criterion:** Efficiency
- **Location:** [`backend/app/services/redistribution_service.py`](../backend/app/services/redistribution_service.py); [`backend/app/api/routes/inventory.py#L63-L169`](../backend/app/api/routes/inventory.py#L63-L169)
- **Evidence:** `23` queries on `5` facilities (`39` via counterfactuals) grows linearly per facility, and `/inventory`, `/transfers`, `/truth-engine/issues`, `/consumption-history` return entire tables unpaginated.
- **Recommended Correction:** Reuse `build_stockout_batch_context` inside `evaluate_redistribution_options`, add bounded `limit`/`offset` pagination on list routes, and pause Three.js `frameloop` via `IntersectionObserver` when scrolled offscreen.

---

## Phase 5: Accessibility Findings

Verified via direct CSS token luminance calculation, DOM/ARIA source audit across `frontend/src/`, and inspection of [`tokens.css`](../frontend/src/styles/tokens.css), [`global.css`](../frontend/src/styles/global.css), [`AppShell.tsx`](../frontend/src/components/layout/AppShell.tsx), [`ModalDialog.tsx`](../frontend/src/components/ui/ModalDialog.tsx), and page forms:

#### `[MEDIUM] EVA-08: WCAG AA Contrast Failures on `--text-muted` & Offscreen Mobile Drawer Focus Leak`
- **Criterion:** Accessibility
- **Location:** [`frontend/src/styles/tokens.css#L16`](../frontend/src/styles/tokens.css#L16); [`frontend/src/styles/global.css#L669-L682`](../frontend/src/styles/global.css#L669-L682); [`frontend/src/components/ui/ModalDialog.tsx#L39`](../frontend/src/components/ui/ModalDialog.tsx#L39); [`frontend/src/pages/LoginPage.tsx#L88`](../frontend/src/pages/LoginPage.tsx#L88)
- **Evidence:**
  1. Direct relative-luminance computation shows `#657067` (`--text-muted`) achieves only **`4.36:1`** on `--bg-canvas` (`#f3ebdd`) and **`4.02:1`** on `--bg-muted` (`#ebe2d2`) — below WCAG 2.1 AA `4.5:1` (`5.16:1` on `#ffffff` passes).
  2. Under `@media (max-width: 960px)` (`global.css#L669-L677`), closed `.sidebar` only applies `transform: translateX(-100%)` without `visibility: hidden` or React `inert`, leaving offscreen sidebar navigation links reachable via `Tab` at `768px`, `390px`, and `360px`.
  3. `ModalDialog.tsx#L39` uses `<h1>` while `AppShell.tsx#L143` also renders `<h1>` (dual `<h1>` landmark when dialogs open).
  4. `aria-invalid` count across all `frontend/src/*.tsx` files is **`0`**, and `NetworkDigitalTwinPage.tsx` `<form>` has `live_or_alert = 0`.
- **Recommended Correction:** Darken `--text-muted` to `#586259` (`>= 5.0:1` on `#f3ebdd` and `#ebe2d2`), set `visibility: hidden` / `inert` when mobile `.sidebar` is collapsed, switch `ModalDialog` title to `<h2>`, and bind `aria-invalid` + `aria-describedby` on form validation errors.

---

## Phase 6 & 7: Problem Alignment & Automated Verification Status

### Verification Executed in This Audit
- **Backend Automated Tests (`cd backend; .\.venv\Scripts\pytest.exe -v`):** **`47 / 47 passed`**, `0` failed, `0` skipped (`37.49 s`), covering auth/RBAC, courier atomic acceptance/OTP/settlement, Truth Engine 5+ checks, M4/M4.1/M4.2/M4.3/M4.4 regressions, and SQLite Alembic cycle.
- **Frontend Production Build (`cd frontend; cmd /c "npm run build"`):** **`tsc --noEmit && vite build` exited `0`** (`✓ built in 17.05s`, `3141` modules).
- **M4.4 Paired Benchmark Re-execution (`run_m44_benchmarks.py`):** Confirmed byte-identical deterministic CSV metrics (`M44_CALIBRATION`, `M44_HELDOUT`).
- **Problem Alignment:** All six intelligence engines (`truth_engine.py`, `stockout_service.py`, `expiry_service.py`, `redistribution_service.py`, `counterfactual_service.py`, `network_simulation_service.py`) and dispatch (`dispatch_service.py`) operate deterministically over relational DB models rather than fake frontend stubs. No fake AI chat or fabricated real-time GPS claims exist.

---

## Consolidated Separation Summary

### 1. Confirmed Defects
- **`EVA-01` (HIGH):** M4.4 held-out `100%` recall rests on `17` unique structural templates replicated `4–8x` with `72%` positive skew; cross-test on M4.3's balanced `432`-scenario factorial gives `Recall 0.830, Precision 0.676`.
- **`EVA-02` (HIGH):** `FACILITY_STAFF` can self-resolve `UNUSUAL_STOCK_JUMP` quarantines and `resolve_validation_issue` lacks `corrected_quantity >= reserved_quantity` guard.
- **`EVA-03` (MEDIUM):** `GET /api/v1/inventory/batches` leaks batch records across facilities; global `(medicine_id, batch_number)` uniqueness creates cross-facility `409` DoS.
- **`EVA-04` (MEDIUM):** Non-atomic `job.otp_attempts += 1` under SQLite; no JWT logout revocation.
- **`EVA-05` (MEDIUM):** `build_stockout_batch_context` can read supplier lead time / reliability from a `CANCELLED` PO when chronologically earliest.
- **`EVA-06` (MEDIUM):** Alembic `1e24a3a5371b` adds `NOT NULL` columns without `server_default`; `RateLimitMiddleware` buckets unguarded proxy IPs with unbounded map growth.
- **`EVA-07` (MEDIUM):** N+1 query loops in `redistribution_service.py` (`23` queries) & `counterfactual_service.py` (`39` queries); unpaginated list endpoints.
- **`EVA-08` (MEDIUM):** `--text-muted` fails WCAG AA contrast on `#f3ebdd` (`4.36:1`) and `#ebe2d2` (`4.02:1`); collapsed mobile `.sidebar` remains keyboard-focusable; `ModalDialog` duplicates `<h1>`; `0` `aria-invalid` bindings on forms.

### 2. Potential Risks
- Three.js `frameloop="always"` stays active whenever animated non-disrupted routes exist (`NetworkSceneCanvas.tsx#L215`), raising idle battery/GPU usage on laptops/phones.
- Counterfactual `net_benefit_reference_inr` depends on configurable weights (`180 INR/day` + criticality tiers), mitigated cleanly in UI/assumptions via M4.2 `assumption_sensitive` flags.

### 3. Unverified Capabilities
- **PostgreSQL Runtime Execution & Concurrency Locking:** Server migrations (`alembic upgrade` under `POSTGRESQL`), native `SELECT ... FOR UPDATE` row-locking contention, and psycopg2 connection pooling were **not executed**.
- **Post-Milestone 4.4 Live Browser Multi-Viewport Audit:** Visual rendering, keyboard tab order, and `360px/390px/768px/1440px` overflow after Milestone 4.4 changes to `IntelligencePage.tsx` and `FacilityPortalPage.tsx` remain unverified in a live browser (`playwright` absent in `.venv`).
- **Real-World Clinical / Epidemiological Predictive Validity:** Unestablished — all historical and ground-truth ledgers are synthetic models.

### 4. Environmental Limitations
- Local `postgresql-x64-18` accepts TCP connections on `127.0.0.1:5432`, but requires interactive password authentication (`fe_sendauth: no password supplied`), `MEDGUARD_DATABASE_URL` and `backend/.env` are unset, Docker Desktop Linux Engine daemon is stopped, and Python `playwright` is not installed in `backend/.venv`.
