# MEDGUARD: Critical Product Remediation Report

**Date:** 2026-12-10  
**Workspace:** `C:\Users\USER\Downloads\medgaurd`  
**Scope:** Remediation of all P0 and P1 product defects identified in [`audits/RAPID_PRODUCT_EXPERIENCE_AUDIT.md`](./RAPID_PRODUCT_EXPERIENCE_AUDIT.md) without weakening validation/security rules or altering core backend domain math.

---

## 1. Defects, Root Causes & Implemented Fixes

### P0 #1 — Digital Twin 3D Crash & Dishonest Fallback Labeling
- **Root Causes:**
  1. [`frontend/vite.config.ts`](../frontend/vite.config.ts) omitted `optimizeDeps.include` for lazy-loaded 3D and charting libraries (`three`, `@react-three/fiber`, `@react-three/drei`, `recharts`, `leaflet`, `lucide-react`, `framer-motion`). On this host, two concurrent user `vite.js` dev server processes (`PID 47276` on `:5173` and `PID 46420` on `:5174`) raced over the shared `node_modules/.vite` cache during lazy dynamic import of `NetworkSceneCanvas.tsx`, yielding HTTP `504 (Outdated Optimize Dep)`.
  2. [`frontend/src/components/three/SupplyNetwork3D.tsx`](../frontend/src/components/three/SupplyNetwork3D.tsx) only checked `detectWebGL()` before rendering and did not update its parent state when `WebGLErrorBoundary` caught a lazy-import or Canvas error. As a result, the fallback 2D OpenStreetMap rendered while the header still displayed `"Interactive 3D Studio View"` and `"Switch to 2D Accessible Map"`.
- **Fixes:**
  - Added `optimizeDeps.include` in [`frontend/vite.config.ts`](../frontend/vite.config.ts) for `'three'`, `'@react-three/fiber'`, `'@react-three/drei'`, `'recharts'`, `'leaflet'`, `'lucide-react'`, and `'framer-motion'`.
  - Added `lazyWithRetry`, `onError={() => setCanvasFailed(true)}` on `WebGLErrorBoundary`, `Retry 3D View`, and strict `isShowing3D = webglReady && !prefer2DMode && !canvasFailed` gating in [`frontend/src/components/three/SupplyNetwork3D.tsx`](../frontend/src/components/three/SupplyNetwork3D.tsx). The status caption (`data-render-mode="3d" | "2d"`) now strictly matches the active renderer (`Interactive 3D Studio View` vs. `WebGL unavailable — Accessible 2D OpenStreetMap fallback active` vs. `3D renderer unavailable in this session — Accessible 2D OpenStreetMap fallback active`).
- **Verification Evidence:**
  - **Production build (`vite preview` on `http://127.0.0.1:4173`):** Actual Three.js WebGL `<canvas>` rendered (`652.95 x 458px`, `webglPixelsPresent: true`, `0` console/page/API errors). Screenshot: [`prod-digital-twin-3d.png`](../artifacts/remediation-qa/prod-digital-twin-3d.png).
  - **WebGL-disabled browser (`--disable-webgl --disable-webgl2`):** `data-render-mode="2d"`, Leaflet fallback rendered with honest caption `"WebGL unavailable — Accessible 2D OpenStreetMap fallback active. Click any facility to inspect."`. Screenshot: [`webgl-disabled-fallback.png`](../artifacts/remediation-qa/webgl-disabled-fallback.png).
  - **Live dual-server dev (`http://127.0.0.1:5173`):** **NOT RESOLVED ON `:5173` DURING DUAL-PROCESS RUN** — while external dev processes `PID 47276` (`:5173`) and `PID 46420` (`:5174`) simultaneously rewrite `node_modules/.vite/deps_temp_*`, `:5173` still threw `504 (Outdated Optimize Dep)` (`devErrors: 75`), though `SupplyNetwork3D` now catches it cleanly without mislabeling 2D as 3D ([`dev-digital-twin-3d.png`](../artifacts/remediation-qa/dev-digital-twin-3d.png)).

### P0 #2 — Digital Twin Scenario Outputs & PIP Banner Sync
- **Root Causes:**
  1. [`frontend/src/pages/NetworkDigitalTwinPage.tsx`](../frontend/src/pages/NetworkDigitalTwinPage.tsx) collapsed headline KPI cards to `critical_or_high_count` (`6`) and `proposed_interventions.length` (`6`), hiding `total_projected_shortage_units`, `MODERATE` shifts, and `risk_counts` breakdowns (`Demand Spike` vs. `Supplier Delay` showed identical `5 / 5 / 3 / 5 / 0` headline cards in the prior DB state).
  2. `Scenario Name` stayed hardcoded on `"Monsoon Demand Surge + Warehouse Stress"` when changing `Disruption Scenario`.
  3. Post-simulation `riskByFacilityId` omitted baseline `filteredPredictions`, causing non-affected `INSUFFICIENT_DATA` hubs (`Central Regional Medical Warehouse`) to flip to `LOW`.
- **Fixes:**
  - Updated the 5 KPI cards and PIP banner in [`NetworkDigitalTwinPage.tsx`](../frontend/src/pages/NetworkDigitalTwinPage.tsx) to surface `total_projected_shortage_units` (`baseline -> shock (+delta) -> post-intervention`), staged units, and `CRITICAL / HIGH / MODERATE` counts.
  - Added dual-axis comparison chart (`Projected Shortage Units` + `Critical / High Risk Pairs`, `isAnimationActive={false}`), `SCENARIO_DEFAULT_NAMES` auto-sync on dropdown change, baseline-preserving `riskByFacilityId`, and per-intervention `"Plan"` links to `/redistribution`.
- **Before vs. After Verification (`DEMAND_SPIKE` vs. `SUPPLIER_DELAY` on live API & UI):**
  - `DEMAND_SPIKE`: API `521 -> 989 -> 0` units (`6 Crit / 0 High / 2 Mod`, `1,009` staged) matched UI KPIs `['521', '989', '3', '6', '0']` and PIP banner (`DEMAND SPIKE ("Demand Spike Stress Test"): 989 projected shortage units...`). Screenshot: [`prod-twin-sim-1.png`](../artifacts/remediation-qa/prod-twin-sim-1.png).
  - `SUPPLIER_DELAY`: API `521 -> 911 -> 0` units (`5 Crit / 1 High / 0 Mod`, `931` staged) matched UI KPIs `['521', '911', '3', '6', '0']` and PIP banner (`SUPPLIER DELAY ("Supplier Delivery Delay Stress Test"): 911 projected shortage units...`). Screenshot: [`prod-twin-sim-2.png`](../artifacts/remediation-qa/prod-twin-sim-2.png).

### P0 #3 — Redistribution Workflow Navigation
- **Root Cause:** [`AdminCommandCentrePage.tsx`](../frontend/src/pages/AdminCommandCentrePage.tsx) linked `Open Redistribution Engine ->` to static `/redistribution`, and [`RedistributionPage.tsx`](../frontend/src/pages/RedistributionPage.tsx) ignored URL parameters and defaulted statically to `PHC-EAST-01` + `MED-AMX-03`.
- **Fixes:** Added `?facility_id=&medicine_id=&qty=` support via `useSearchParams` plus dynamic default selection of the top actionable `CRITICAL`/`HIGH` shortage prediction (`avg_daily_consumption > 0`) in [`RedistributionPage.tsx`](../frontend/src/pages/RedistributionPage.tsx), and wired both the main button and per-row `Evaluate ->` links in [`AdminCommandCentrePage.tsx`](../frontend/src/pages/AdminCommandCentrePage.tsx).
- **Verification:** Clicking `Open Redistribution Engine ->` routed to `/redistribution?facility_id=4&medicine_id=5` (`Eastside PHC — Paracetamol 500mg`), excluded the `900` quarantined units, selected `Northview District Hospital` (`280` units, `1520 / 250` protected reserve, `INR 466`, `Request Transfer` enabled), and ranked `REDISTRIBUTE` ahead of `DO_NOTHING`, `PROCURE`, and `HYBRID` ([`prod-redistribution.png`](../artifacts/remediation-qa/prod-redistribution.png)).

### P1 #4 — Desktop Table Clipping at `1440px`
- **Root Cause:** `.data-table th { white-space: nowrap; }` and `0.9rem 1.05rem` cell padding in [`frontend/src/styles/global.css`](../frontend/src/styles/global.css) pushed wide multi-column tables (`TruthEnginePage` `7` cols `1177px`, `RedistributionPage` `8` cols `1164px`, `Admin` priority table `627px` in `587px`) past card boundaries.
- **Fixes:** Enabled header wrapping, added `.table-compact`, ensured `.btn { white-space: nowrap; overflow-wrap: normal; }` so buttons do not wrap mid-word, condensed column layouts across [`TruthEnginePage.tsx`](../frontend/src/pages/TruthEnginePage.tsx), [`RedistributionPage.tsx`](../frontend/src/pages/RedistributionPage.tsx), [`IntelligencePage.tsx`](../frontend/src/pages/IntelligencePage.tsx), and [`AdminCommandCentrePage.tsx`](../frontend/src/pages/AdminCommandCentrePage.tsx), and aligned the Admin `Network Health & Governance` panel to top (`alignSelf: 'start'`).
- **Verification:** `overflowsContainer: False` on every table in `Admin`, `Truth Engine` (`Resolve` button visible at `x=1277, w=80 <= 1440` in [`prod-truth-engine.png`](../artifacts/remediation-qa/prod-truth-engine.png)), `Redistribution` (`Outcome Summary` visible in [`prod-redistribution.png`](../artifacts/remediation-qa/prod-redistribution.png)), and `Intelligence`.

### P1 #5 — Misleading "AI" Terminology
- **Root Cause & Fix:** Left sidebar navigation in [`frontend/src/components/layout/AppShell.tsx`](../frontend/src/components/layout/AppShell.tsx#L35) used `"Stockout & Expiry AI"`. Renamed to `"Stockout & Expiry Intelligence"`. Verified zero remaining `"Stockout & Expiry AI"` strings across `frontend/src/`.

### P1 #6 — Admin Alert Counts & `INSUFFICIENT_DATA` Transparency
- **Root Cause & Fix:** [`AdminCommandCentrePage.tsx`](../frontend/src/pages/AdminCommandCentrePage.tsx) labeled `6` total (`5 CRITICAL + 1 HIGH`) as `"Critical Alerts"` and dropped `7` `INSUFFICIENT_DATA` records from the risk chart. Relabeled the tile **`Urgent Alerts`** with subline `{criticalOnlyCount} Critical · {highOnlyCount} High` and added the explicit **`No Data`** (`INSUFFICIENT_DATA`) bar to `Network Stockout Risk Breakdown` (`5 + 1 + 0 + 9 + 7 = 22`). Verified in [`dev-admin.png`](../artifacts/remediation-qa/dev-admin.png).

### P1 #7 — Truth Engine Demo Database Contamination (`QA-NEG-TEST-999`)
- **Root Cause:** Prior browser QA wrote `'QA-NEG-TEST-999'` (`CONSUMPTION -9999`) and synthetic deliveries into local `medguard_dev.db`.
- **Fix:** Added production-guarded `reset_synthetic_network()` in [`backend/app/services/seed_service.py`](../backend/app/services/seed_service.py) and `--reset-demo` CLI option in [`backend/scripts/seed.py`](../backend/scripts/seed.py) (deleting app table rows in FK-safe order while preserving `alembic_version`, then invoking `seed_synthetic_network()`). Re-ran `.venv\Scripts\python.exe scripts\seed.py --reset-demo` against `medguard_dev.db`, removing `QA-NEG-TEST-999` while retaining all `3` genuine seeded Truth Engine anomalies (`STALE_INVENTORY`, `EXPIRY_CONTRADICTION`, `UNUSUAL_STOCK_JUMP`).

### P1 #8 — Intelligence Runway Chart Readability
- **Root Cause & Fix:** 2-line Y-axis category text in `270px` vertical chart caused label collisions, and Recharts mount animations hid short bars. Increased chart height proportionally (`Math.max(290, runwayChartData.length * 38)`), widened `YAxis` (`width={165}`, `interval={0}`), disabled animation (`isAnimationActive={false}`), and plotted both `confirmedDays` and `projectedDays` in [`IntelligencePage.tsx`](../frontend/src/pages/IntelligencePage.tsx). Checked at `1440px`, `768px`, `390px`, and `360px` ([`prod-intel-360.png`](../artifacts/remediation-qa/prod-intel-360.png)).

---

## 2. Files Changed

- [`backend/app/services/seed_service.py`](../backend/app/services/seed_service.py)
- [`backend/scripts/seed.py`](../backend/scripts/seed.py)
- [`backend/tests/test_milestone4_6_product_remediation.py`](../backend/tests/test_milestone4_6_product_remediation.py) *(new regression suite)*
- [`frontend/vite.config.ts`](../frontend/vite.config.ts)
- [`frontend/src/styles/global.css`](../frontend/src/styles/global.css)
- [`frontend/src/components/layout/AppShell.tsx`](../frontend/src/components/layout/AppShell.tsx)
- [`frontend/src/components/three/SupplyNetwork3D.tsx`](../frontend/src/components/three/SupplyNetwork3D.tsx)
- [`frontend/src/pages/AdminCommandCentrePage.tsx`](../frontend/src/pages/AdminCommandCentrePage.tsx)
- [`frontend/src/pages/IntelligencePage.tsx`](../frontend/src/pages/IntelligencePage.tsx)
- [`frontend/src/pages/NetworkDigitalTwinPage.tsx`](../frontend/src/pages/NetworkDigitalTwinPage.tsx)
- [`frontend/src/pages/RedistributionPage.tsx`](../frontend/src/pages/RedistributionPage.tsx)
- [`frontend/src/pages/TruthEnginePage.tsx`](../frontend/src/pages/TruthEnginePage.tsx)

---

## 3. Exact Tests & Verification Executed (Post-Final Edit)

| Check | Exact Command / Runner | Result | Details |
| --- | --- | --- | --- |
| Demo DB clean reseed | `.\.venv\Scripts\python.exe scripts\seed.py --reset-demo` | **PASS** | `facilities: 5`, `users: 8`, `medicines: 8`, `batches: 10`, `inventory_records: 23`, `open_truth_issues: 3` (`QA-NEG-TEST-999` absent) |
| Full backend test suite | `.\.venv\Scripts\python.exe -m pytest -v` | **PASS** | **`58 passed, 7 warnings in 37.30s`** (includes 4 new tests in `test_milestone4_6_product_remediation.py`) |
| Frontend typecheck & production build | `npm.cmd run build` (`tsc --noEmit && vite build`) | **PASS** | `3141` modules transformed cleanly in `11.49s`; `0` TypeScript errors |
| Production Playwright E2E + 3D + 4 viewports | `verify_remediation.mjs` vs `http://127.0.0.1:4173` (`vite preview`) | **PASS** | `0` console errors, `0` page errors, `0` failed API calls; Three.js 3D `<canvas>` active (`webglPixelsPresent: true`); `20/20` responsive checks (`1440/768/390/360 × 5 pages`) `overflowX: false` |
| WebGL-unavailable 2D fallback | Chromium `--disable-webgl --disable-webgl2` on `:5173` | **PASS** | `data-render-mode="2d"`, Leaflet fallback mounted, honest fallback caption displayed |
| Live Vite dev (`:5173`) Playwright check | `verify_remediation.mjs` vs `http://127.0.0.1:5173` | **PARTIAL / ENV CONFLICT** | All tables, routing, scenario metrics, and DB cleanliness **PASS** (`responsiveOverflows: []`); `/network-3d` 3D chunk hit `504 Outdated Optimize Dep` (`75` errors) because two external Vite processes (`PID 47276` on `:5173` and `PID 46420` on `:5174`) concurrently mutate `node_modules/.vite` (remediated safely in UI via honest 2D fallback) |

---

## 4. Remaining Unresolved / Open Items

- **Duplicate Host Vite Dev Servers (`:5173` & `:5174`):** Stopping the redundant second `vite.js` instance (`PID 46420` on `:5174`) or running a single `vite --force` process prevents concurrent `.vite/deps` cache races in local dev; **NOT TESTED** with a single restarted dev server (`PID 46420`/`47276` belong to external host terminals and were left running untouched).
- **Sticky Topbar vs. Drei `<Html>` Overlay Order:** During scrolled captures on `/network-3d` ([`prod-twin-sim-1.png`](../artifacts/remediation-qa/prod-twin-sim-1.png)), floating 3D `@react-three/drei` `<Html>` facility labels render above the scrolled `.topbar` sticky header due to high default Three `<Html>` z-index (`zIndexRange` not capped below `.topbar` `z-index: 30`). Marked **NOT FIXED** (minor visual layering on scroll, zero functional impact).
