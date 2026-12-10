# MEDGUARD: Rapid Product Experience Audit

**Date:** 2026-12-10  
**Workspace:** `C:\Users\USER\Downloads\medgaurd`  
**Evaluator Mode:** Independent Product Evaluator (live Chrome Playwright inspection against `http://127.0.0.1:5173` + FastAPI `http://127.0.0.1:8000` on active local database; **zero application code modified**).

---

## Executive Verdict

MEDGUARD's **backend intelligence engines are genuinely computed and non-decorative** (Truth Engine quarantine exclusion, reserve-protected donor transfers, 4-strategy counterfactual math, and differentiated Digital Twin shortage-unit projections all ran live with real database state). However, **the frontend presentation severely undersells and actively obscures its best engineering** due to three high-impact UX failures observed live:
1. **The 3D Supply Network canvas crashed to `Outdated Optimize Dep` (`504`) across every Playwright session (`canvasCount = 0`)**, silently rendering the 2D OpenStreetMap inside `WebGLErrorBoundary` while leaving the UI header claiming `"Interactive 3D Studio View"` and `"Switch to 2D Accessible Map"`.
2. **Horizontally clipped desktop tables** cut off the primary **`Resolve` action column on Inventory Truth Engine (`1177px` inside `1033px`)**, clip **`RISK` badges on Admin Priority Alerts (`627px` inside `587px`)**, and slice off the **`OUTCOME` column on Counterfactual Decisions (`1164px` inside `1033px`)** at standard `1440x900` width.
3. **Misleading naming, hidden deltas, and broken workflow continuity:** left sidebar labels deterministic statistics as **`"Stockout & Expiry AI"`**, Admin calls `4 CRITICAL + 1 HIGH` **`"CRITICAL ALERTS: 5"`** while showing only `15` of `22` pairs on its risk bar chart, Redistribution defaults to a **non-shortage (`BLOCKED / DO_NOTHING`) item** instead of linking directly from the urgent alert, and Digital Twin hides `total_projected_shortage_units` (`414 -> 754` vs `698`), making `Demand Spike` and `Supplier Delay` look deceptively identical (`5 / 5 / 3 / 5 / 0`) at the KPI headline level.

---

## 1. Audited Live Experiences

### A. Admin Command Centre (`/admin`)
- **Screenshot Artifacts:** [`admin-desktop.png`](../artifacts/product-audit/admin-desktop.png) | [`admin-full.png`](../artifacts/product-audit/admin-full.png)
- **What Works:**
  - The top **Priority Shortage Alerts** table immediately surfaces the two most urgent shortages (`Eastside Primary Health Centre — Paracetamol 500mg: 0 tablets (900 excluded), 0 days CRITICAL`; `Southvalley PHC — Metformin 500mg: 0 tablets (480 excluded), 0 days CRITICAL`).
  - Showing `(900 excluded)` right next to `0 tablets` cleanly connects Truth Engine quarantine to clinical stockout urgency.
  - PIP banner (`"3 facilities need attention today."`) accurately matches the `3` unique critical/high facilities (`PHC-EAST-01`, `PHC-SOUTH-01`, `CHC-WEST-01`) returned by `/api/v1/intelligence/stockout-predictions`.
- **Where It Fails:**
  - **KPI vs. Chart Label Mismatch:** `CRITICAL ALERTS` tile displays **`5`**, whereas `/api/v1/intelligence/stockout-predictions` returns **`4` `CRITICAL` + `1` `HIGH`** (accurately shown as `4` and `1` in the `Network Stockout Risk Breakdown` chart below!). Meanwhile, that bar chart plots only `15` items (`4 Critical, 1 High, 0 Moderate, 10 Low`) and silently omits the **`7` `INSUFFICIENT_DATA`** pairs (`22` total), without any footnote explaining why 7 items disappeared.
  - **Misleading Nav Label (`Stockout & Expiry AI`):** Sidebar calls the deterministic forecasting module **`Stockout & Expiry AI`** despite project rules prohibiting describing deterministic statistics as AI/ML.
  - **Disconnected Next Actions & Missing Transfer Visibility:** Clicking `Open Redistribution Engine ->` goes to `/redistribution` with **no deep-link context** (`Paracetamol 500mg` is not pre-selected; user lands on `Amoxicillin 500mg` -> `BLOCKED`). Similarly, `Active Transfers & Courier Fleet` announces `"3 simulated couriers · 2 transfer requests"`, yet renders **zero transfer requests** (only the 3 courier availability rows) while `PENDING TRANSFERS` reads `0`.
  - **Layout Defects:** Right-hand `Network Health & Governance` card stretches to match the left table height, creating two large empty white voids above and below the 4 metric tiles; left-hand `Priority Shortage Alerts` table (`627px`) overflows its container (`587px`), slicing the `CRITICAL` pills on desktop.

### B. Inventory Truth Engine (`/truth-engine`)
- **Screenshots:** [`truth-engine-desktop.png`](../artifacts/product-audit/truth-engine-desktop.png) | [`truth-engine-full.png`](../artifacts/product-audit/truth-engine-full.png) | [`truth-engine-modal.png`](../artifacts/product-audit/truth-engine-modal.png)
- **Genuine Backend Validation (Verified End-to-End):**
  - All 4 open issues show **concrete record-level forensic evidence** (`B-INS-26A`: rejected transaction `'QA-NEG-TEST-999' (CONSUMPTION -9999)` from `320` units; `B-MET-26A`: `38 days` since physical count vs `30 days` threshold; `B-SAL-BAD`: expiry `2025-11-01` <= mfg `2026-06-15`; `B-PCM-26A`: unexplained jump `20 -> 900 (+880)` without receipt reference).
  - Cross-checking `/redistribution` on `Eastside PHC + Paracetamol 500mg` confirms quarantine genuinely blocks unsafe stock: `900` units are excluded (`current_confirmed_stock = 0`), forcing `Northview District Hospital` (`1800` available, `250` protected reserve, `1534` remaining after `266` transfer) instead of allocating quarantined units.
  - `Run Truth Scan` returns HTTP `200`; clicking `Resolve` opens a genuine modal (`Corrected Physical Quantity` + `Resolution & Verification Note`).
- **Critical UX Defects:**
  - **Resolution Action Column Completely Invisible at `1440px` Desktop:** The issue table (`1177px`) overflows its card (`1033px`), pushing the entire **`ACTION | Resolve` column completely off-screen to the right** (`truth-engine-full.png`). Until a user/evaluator horizontally scrolls inside the table container, it appears **impossible to resolve any Truth Flag from the UI**.
  - **Leftover QA Record Polluting Demo Data:** Top issue `'QA-NEG-TEST-999'` is an uncleaned test transaction sitting in `medguard_dev.db`, which immediately undermines demo credibility to an evaluator.
  - **Raw ID Codes in Form Controls:** The manual transaction dropdown displays raw internal identifiers (`HUB-CENTRAL-01 · MED-INS-01 · B-II...`) truncated mid-code.

### C. Supply Network Digital Twin (`/network-3d`)
- **Screenshots:** [`digital-twin-initial.png`](../artifacts/product-audit/digital-twin-initial.png) | [`digital-twin-2d.png`](../artifacts/product-audit/digital-twin-2d.png) | [`digital-twin-scenario-1.png`](../artifacts/product-audit/digital-twin-scenario-1.png) | [`digital-twin-scenario-2.png`](../artifacts/product-audit/digital-twin-scenario-2.png)
- **Live 3D Failure & Broken Fallback Messaging:**
  - On **both** initial SPA navigation and clean reload to `/network-3d` against the running Vite dev server (`http://127.0.0.1:5173`), Chromium logged **`3–4` HTTP `504 (Outdated Optimize Dep)` errors and `TypeError: Failed to fetch dynamically imported module: .../NetworkSceneCanvas.tsx`**, producing **`canvasCount = 0`** (Three.js 3D topology never rendered).
  - `WebGLErrorBoundary` caught the failure and rendered the Leaflet 2D OpenStreetMap fallback cleanly—**however, the outer container caption above the map continued stating `"Interactive 3D Studio View — Drag to orbit, scroll to zoom, click any facility to inspect."` alongside the button `"Switch to 2D Accessible Map"` while already displaying a 2D map**, with zero warning banner that 3D failed to initialize. Clicking `"Switch to 2D Accessible Map"` properly switched header text to `"Accessible 2D OpenStreetMap View"` and toggled `"Switch to 3D View"`.
- **Two-Scenario Simulation Verification (`DEMAND_SPIKE` vs `SUPPLIER_DELAY`):**
  - **Backend Delta Verified (`POST /api/v1/simulations/network -> 200`):**
    - Baseline: `4 CRITICAL`, `1 HIGH`, `7 INSUFFICIENT_DATA`, **`414` projected shortage units**.
    - **`DEMAND_SPIKE (2.5x)`:** Escalates to **`5 CRITICAL` (`Ceftriaxone 1g` becomes `CRITICAL`), `2 MODERATE` (`Oxytocin`, `Amoxicillin`), `754` projected shortage units**, proposing 5 transfers (`ORS 234`, `Paracetamol 246`, `Ceftriaxone 54`, `Metformin 220`, `Salbutamol 20`).
    - **`SUPPLIER_DELAY (5d)`:** Keeps **`4 CRITICAL + 1 HIGH`, `1 MODERATE` (`Amoxicillin`), `698` projected shortage units**, proposing 5 transfers with lower quantities (`ORS 215`, `Paracetamol 228`, `Ceftriaxone 49`, `Metformin 206`, `Salbutamol 20`).
  - **UI Clarity & Sticky Overlap Failures:**
    - **Identical Headline KPIs Across Different Scenarios:** The UI's 5 summary cards (`1. BASELINE AT-RISK: 5`, `2. SHOCK IMPACT: 5`, `3. AFFECTED FACILITIES: 3`, `4. INTERVENTIONS: 5`, `5. POST-INTERVENTION: 0`) merge `CRITICAL` and `HIGH` and **omit `total_projected_shortage_units` (`414` -> `754` vs `698`)**, making `Demand Spike` and `Supplier Delay` show identical summary metrics (`5 / 5 / 3 / 5 / 0`).
    - **Stale Scenario Name in PIP Banner:** Changing the dropdown from `Demand Spike` to `Supplier Delivery Delay` left `Scenario Name` stuck at `"Monsoon Demand Surge + Warehouse Stress"`, causing PIP to announce `"Simulation 'Monsoon Demand Surge + Warehouse Stress' impacted 3 facilities"` after running a Supplier Delay test.
    - **Contradictory Inspector Badge & Missing Action Bridge:** `Facility Node Inspector` switched `Central Regional Medical Warehouse` from `INSUFFICIENT DATA` before simulation to `LOW` after simulation, even though every individual batch inside it still showed `INSUFFICIENT DATA`. Additionally, the `Proposed Redistribution Interventions (5)` table is read-only (no `Execute / Stage Transfer` action).

---

## 2. Page Scores (0–10, Brutally Honest)

| Experience Page | Problem Clarity | Visual Hierarchy | Functional Depth | Decision Usefulness | Demo Impact | Page Mean |
| --- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Admin Command Centre (`/admin`)** | 8/10 | 5/10 | 7/10 | 7/10 | 6/10 | **6.6/10** |
| **Inventory Truth Engine (`/truth-engine`)** | 9/10 | 5/10 | 9/10 | 8/10 | 7/10 | **7.6/10** |
| **Redistribution & Counterfactuals (`/redistribution`)** | 8/10 | 5/10 | 9/10 | 8/10 | 6/10 | **7.2/10** |
| **Stockout & Expiry Intelligence (`/intelligence`)** | 8/10 | 4/10 | 9/10 | 8/10 | 5/10 | **6.8/10** |
| **Supply Network Digital Twin (`/network-3d`)** | 7/10 | 5/10 | 8/10 | 6/10 | 4/10* | **6.0/10** |

*\*Digital Twin Demo Impact penalized heavily because the signature 3D Three.js canvas failed to load (`504 Outdated Optimize Dep`) in the live running app, silently dropping to 2D under a misleading `"Interactive 3D Studio View"` label, plus Recharts bar animation delay left chart bars empty immediately after simulation 1.*

---

## 3. Complete Journey Verification (`Admin -> Shortage -> Anomaly -> Redistribution -> Twin`)

| Step | Action Performed | Result | Verdict |
| --- | --- | --- | --- |
| 1. Admin Login | `Command Admin` demo sign-in (`1440x900`) | `POST /api/v1/auth/login -> 200`, routed to `/admin` | **PASS** |
| 2. Identify Shortage | Read Priority Alerts on `/admin` | `Paracetamol 500mg` (`0d`, `900 excluded`) & `Metformin 500mg` (`0d`, `480 excluded`) clearly ranked at top | **PASS (with clipped RISK badge)** |
| 3. Inspect Anomaly | Navigated to `/truth-engine`, clicked `Run Truth Scan`, scrolled to open `Resolve` modal | Forensic details + `UNUSUAL_STOCK_JUMP` (`20 -> 900`) & `Resolve` modal functional; button hidden off-screen without scroll | **PARTIAL (UX clipping defect)** |
| 4. Assess Redistribution | Navigated to `/redistribution`, evaluated `Eastside PHC` default (`Amoxicillin`), then selected `Paracetamol 500mg` | Defaulted to `BLOCKED` non-shortage item; switching to `Paracetamol` excluded the 900 quarantined units, proposed `Northview` (`266` units, `INR 466`, `1534/250` reserve safe), and ranked `REDISTRIBUTE` ahead of `DO_NOTHING`/`PROCURE`/`HYBRID` | **PASS (after manual re-selection)** |
| 5. Simulate Disruption | Navigated to `/network-3d`, tested 2D toggle, ran `DEMAND_SPIKE` then `SUPPLIER_DELAY` | 3D canvas failed (`504 Outdated Optimize Dep`, 3 pageerrors); 2D fallback rendered; backend scenarios produced distinct shortage-unit & risk outputs (`754` vs `698` units), partially masked by KPI summary aggregation | **PARTIAL (3D load failed in live dev server; KPI diff obscured)** |

---

## 4. Consolidated Findings

### Three Strongest Elements
1. **Truth Engine -> Stockout -> Redistribution Enforcement Is Real:** Quarantine (`900 excluded`) visibly propagates from `/truth-engine` to `/admin`, `/intelligence`, and `/redistribution` rather than being isolated alert theatre.
2. **Reserve-Protected Math & Counterfactual Transparency:** Every recommendation prints donor remaining stock vs. protected reserve (`1534 / 250`), transport cost (`INR 466`), feasibility gates, explicit model assumptions, and disclaimer text.
3. **Genuine Forensic Anomaly Explanations:** Truth Engine issues explain exact numeric contradictions (`20 -> 900 (+880)`, expiry `2025-11-01` vs mfg `2026-06-15`, `38d` vs `30d` threshold) rather than vague warnings.

### Three Weakest Elements
1. **Broken Live 3D Module Loading + Misleading 3D Fallback Caption:** In the live dev environment, `/network-3d` fails to fetch `NetworkSceneCanvas.tsx` (`504 Outdated Optimize Dep`) and displays a 2D map labeled `"Interactive 3D Studio View"`.
2. **Pervasive Table Clipping Across Core Decision Pages (`1440px`):** `Resolve` buttons on `/truth-engine`, `OUTCOME` column on `/redistribution`, `RISK` badges on `/admin`, and `SUPPLIER` column on `/intelligence` are horizontally clipped off at standard desktop width.
3. **Broken Chart Aesthetics & Clumsy Cross-Page Transitions:** Intelligence runway bar chart squishes 22 facility-medicine labels (`PHC-EAST-01`, `MED-PCM-05`) into unreadable overlap with near-empty bars (`intelligence-full.png`); Redistribution counterfactual chart renders bars invisible/unscaled between `INR k` and `Days` (`redistribution-shortage.png`); Admin shortage alerts lack click-through pre-selection into `/redistribution`.

### Broken Interactions, Misleading Numbers/Labels & Mismatches
- **Broken/Failing Runtime Load:** `NetworkSceneCanvas.tsx` `504 (Outdated Optimize Dep)` -> 4 console errors & 3 `pageerror` exceptions on `/network-3d` during Playwright sessions.
- **Misleading Label:** Sidebar `"Stockout & Expiry AI"` contradicts MEDGUARD's deterministic statistical engine disclosure.
- **Misleading KPI / Missing Items:** Admin `CRITICAL ALERTS: 5` counts `4 CRITICAL + 1 HIGH`; Admin risk bar chart totals `15` without disclosing `7` `INSUFFICIENT_DATA` pairs; `Active Transfers & Courier Fleet` states `"2 transfer requests"` while listing zero transfer requests.
- **Mismatched Inspector & Stale Scenario Labels:** Digital Twin inspector flips `Central Regional Medical Warehouse` between `INSUFFICIENT DATA` (pre-sim) and `LOW` (post-sim) while all medicines inside it say `INSUFFICIENT DATA`; switching disruption scenario leaves `Scenario Name` stuck on `"Monsoon Demand Surge + Warehouse Stress"`.
- **Sticky Header Overlay Artifact & Chart Animation Lag:** On scrolled captures (`digital-twin-scenario-1.png`), sticky chrome overlaps mid-viewport, and Recharts animations delay bar visibility immediately post-simulation.

---

## 5. Top Five Improvements Ranked by Evaluation Impact

1. **Fix 3D Scene Chunk Loading & Honest Fallback UI (`/network-3d`):** Eliminate Vite dev/dynamic-import chunk errors for `NetworkSceneCanvas.tsx` (verify Three.js `<canvas>` actually mounts cleanly in Chromium), and update `WebGLErrorBoundary` fallback UI so it clearly states `"2D Fallback Active"` instead of keeping the `"Interactive 3D Studio View"` label and `"Switch to 2D Accessible Map"` button.
2. **Eliminate Horizontal Table Clipping at `1440px` Across Admin, Truth Engine & Redistribution:** Make table columns responsive (`table-layout` / wrapping / concise labels) so the **`Resolve` button on `/truth-engine`**, `RISK` badges on `/admin`, and `OUTCOME` column on `/redistribution` are 100% visible without horizontal scrolling.
3. **Wire End-to-End Decision Continuity (`/admin` -> `/redistribution` & `/network-3d` -> `/transfers`):** Clicking a shortage row on `/admin` (or `Open Redistribution Engine`) should deep-link `/redistribution?facility_id=...&medicine_id=...` pre-loaded with the most urgent shortage instead of defaulting to `BLOCKED`; Digital Twin intervention rows should link straight to stage a transfer.
4. **Fix Digital Twin Scenario Diff Visibility & Auto-Sync Scenario Titles:** Surface `total_projected_shortage_units` (`414 -> 754` vs `698`), `CRITICAL` vs `HIGH` vs `MODERATE` shifts, and auto-update the default `Scenario Name` when the user switches `Disruption Scenario`, so `Demand Spike` and `Supplier Delay` visibly tell distinct stories at the top of the page.
5. **Clean Up Misleading Labels, Chart Readability & Demo DB Hygiene:** Rename `"Stockout & Expiry AI"` to `"Stockout & Expiry Analytics"` (or `"Intelligence"`), clarify `CRITICAL ALERTS` (`5 Urgent: 4 Critical, 1 High`) and the `7` `INSUFFICIENT_DATA` items on `/admin`, fix the squished/dual-axis Recharts charts on `/intelligence` and `/redistribution` (and disable/shorten Recharts mount animations), and clean leftover `QA-NEG-TEST-999` from `medguard_dev.db`.
