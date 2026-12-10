# MEDGUARD — Milestone 3 Independent Verification Audit

**Audit Date:** 2026-12-08  
**Scope:** Independent verification of Backend Milestones 1–2, Frontend Milestone 3, Database Migrations, Security, Intelligence Math, Performance, and Accessibility.  
**Policy:** No fabricated browser checks, screenshots, or PostgreSQL live runs. Unreachable external checks are explicitly marked **BLOCKED**.

---

## Executive Summary

| Audit Domain | Status | Notes |
| :--- | :--- | :--- |
| Server Startup (`uvicorn` + `vite`) | **PASS** | Both servers started cleanly (`127.0.0.1:8000` and `127.0.0.1:5173`). |
| Live Browser / Console / Mobile Visual Check | **BLOCKED** | Chrome DevTools MCP could not connect (`DevToolsActivePort` missing). |
| 8-Step E2E Transfer -> Dispatch -> OTP Flow | **PASS** | Verified end-to-end via API; OTP expiry gap found and fixed. |
| Intelligence Math & Truth Engine | **PASS (after fix)** | Stockout math exact; fixed near-expiry redistribution cap & Digital Twin partial-shortage math. |
| Security, RBAC, OTP, CORS & Rate Limiting | **PASS (after fix)** | Fixed missing OTP expiry & production default secret guard. |
| Frontend Build & Bundle Analysis | **PASS** | `tsc --noEmit` (0 errors) + `vite build` (`11.37s`); 3D chunk lazy-split (`4.35 kB` + `233.30 kB` gzip). |
| PostgreSQL Offline DDL Generation | **PASS** | All 3 Alembic migrations emitted valid PostgreSQL DDL (`PG_SQL_EXIT=0`). |
| Live PostgreSQL Execution | **BLOCKED** | No `medguard` PostgreSQL database/credentials provisioned locally. |

---

## 1. Runtime Verification

### Commands Executed
```powershell
# Terminal 1 (Backend)
cd backend
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000

# Terminal 2 (Frontend)
cd frontend
cmd /c "npm run dev -- --host 127.0.0.1 --port 5173"
```

### Actual Outputs
- **FastAPI (`uvicorn`):** `INFO: Application startup complete. Uvicorn running on http://127.0.0.1:8000` (**PASS**)
- **Vite (`vite`):** `VITE v5.4.21 ready in 778 ms -> Local: http://127.0.0.1:5173/` (**PASS**)
- **Chrome DevTools Live Browser Verification (`browser` subagent):** **BLOCKED**
  - Error: `Could not connect to Chrome. Check if Chrome is running and remote debugging is enabled by going to chrome://inspect/#remote-debugging. Cause: Could not find DevToolsActivePort for chrome at C:\Users\USER\AppData\Local\Google\Chrome\User Data\DevToolsActivePort`
  - **Consequence:** Browser console errors, live DOM routing/refresh, WebGL runtime fallback, visual layout at `360px` / `390px` / `768px`, and interactive keyboard tab-order checks in a real browser could **not** be executed and remain unverified at runtime.

---

## 2. End-to-End Workflows

Executed via isolated Python audit script (`run_audit.py`) and `pytest` (`test_dispatch_courier.py`) against `TestClient(app)`:

| Step | Action Tested | Result |
| :--- | :--- | :--- |
| 1 | `GET /api/v1/inventory` as `staff.phceast@medguard.demo` | **PASS** (4 facility rows returned, `MED-AMX-03` = 36 units) |
| 2 | `POST /api/v1/transfers` (100 units from `DH-NORTH-01` -> `PHC-EAST-01`) | **PASS** (`201 Created`, `PENDING_APPROVAL`) |
| 3 | `POST /api/v1/transfers/{id}/review` (`APPROVED`) as `admin@medguard.demo` | **PASS** (`200 OK`, reserved 100 units at source, created `DeliveryJob`) |
| 4 | `GET /api/v1/deliveries/offers` as `courier.arjun@medguard.demo` | **PASS** (`pickup_facility_name: None`, `pickup_address: None`, zone-only preview) |
| 5 | `POST /api/v1/deliveries/{job_id}/accept` | **PASS** (`200 OK`, exact pickup/destination revealed; 2-thread race yields `[200, 409]`) |
| 6 | `POST /pickup` -> `POST /in-transit` | **PASS** (`200 OK`; out-of-order `/in-transit` before `/pickup` rejected with `409`) |
| 7 | `GET /api/v1/transfers/{id}/handover-otp` (receiver) + `POST /confirm-delivery` | **PASS** (`200 OK`, `quantity_settled: 100`) |
| 8 | Inventory settlement + OTP replay attempt | **PASS** (Source reservation cleared, destination credited, replay returns `409`) |

---

## 3. Intelligence Correctness (Manual Math vs Backend)

### Manual Calculation Check (`PHC-EAST-01` / `MED-AMX-03`)
From 30 seeded rows in `consumption_history`:
- Manual mean daily burn: `18.0` units/day -> Backend: `18.0` (**EXACT MATCH**)
- Manual sample standard deviation: `1.44` -> Backend: `1.44` (**EXACT MATCH**)
- Manual safety buffer ($\max(60, \lceil 1.65 \times 1.44 \times \sqrt{4} \rceil)$): `60`
- Manual reorder point ($\lceil 18.0 \times 4 + 60 \rceil$): `132` -> Backend: `132` (**EXACT MATCH**)
- Manual days until stockout ($36 / 18.0$): `2.0` -> Backend: `2.0` (**EXACT MATCH**)

### Expiry, Redistribution & Digital Twin Checks
- **FEFO Ordering:** `DH-NORTH-01` batches `B-AMX-26B` (28d) ranked `#1`, `B-AMX-26A` (300d) ranked `#2` (**PASS**).
- **Near-Expiry Redistribution Cap (Defect Found & Fixed):**
  - *Before fix:* A 400-unit 10-day batch at `CHC-WEST-01` was recommended at `350` units for `PHC-EAST-01` (`18/day * 9 usable days = 162 max consumable`), exceeding consumable quantity before expiry (**FAIL**).
  - *After fix:* Capped at `145` units (`int(18 * 9 * 0.9)`), `exceeds_consumable_before_expiry: false` (**PASS**).
- **Digital Twin Partial Mitigation Math (Defect Found & Fixed):**
  - *Before fix:* `_summarize()` did not subtract partial transfer allocations from `total_projected_shortage_units` and dropped `<50%` covered pairs to `MODERATE`.
  - *After fix:* Tracks `allocated_by_pair` and subtracts allocated units from remaining projected shortage; pairs covered `<50%` retain their shocked risk severity (**PASS**).

---

## 4. Security Findings

| Check | Outcome | Observed Evidence |
| :--- | :--- | :--- |
| Password hashing | **PASS** | Argon2id (`$argon2id$...`), plaintext absent from DB. |
| Expired JWT rejection | **PASS** | Token with `exp` in past returned `401 Unauthorized`. |
| CORS origin enforcement | **PASS** | `http://localhost:5173` allowed; `https://evil.example` returned `access-control-allow-origin: null`. |
| Rate limiting (`MEDGUARD_AUTH_RATE_LIMIT_PER_MIN=3`) | **PASS** | 4 rapid `/auth/login` calls returned `[401, 401, 401, 429]`. |
| Role & facility isolation | **PASS** | Couriers blocked (`403`) on `/transfers`, `/deliveries/monitoring`, `/inventory`, `/handover-otp`; facility staff blocked (`403`) on `/audit-logs`, `/simulations/network`, and cross-facility endpoints. |
| OTP attempt limit (5) & replay | **PASS** | 6th attempt returns `423 Locked`; post-delivery replay returns `409 Conflict`. |
| **OTP Expiry (Defect Found & Fixed)** | **PASS (after fix)** | `DeliveryJob` previously lacked `otp_expires_at`; added TTL enforcement (`410 Gone` on expired OTP) and cleared OTP material upon delivery. |
| **Production Default Secret (Defect Found & Fixed)** | **PASS (after fix)** | `create_app()` now raises `RuntimeError` if `MEDGUARD_ENV=production` uses the dev default or `<32`-char secret. |

---

## 5. Performance & Accessibility Audit (Static & Build Verification)

### Bundle & Lazy-Loading Metrics (`npm run build`)
Command: `cd frontend; cmd /c "npm run build"` (`tsc --noEmit && vite build`)
- TypeScript check: **0 errors**
- Build output (`11.37s`):
  - `dist/index.html`: `1.29 kB` (gzip `0.58 kB`)
  - `dist/assets/index-GM38RjqM.css`: `25.16 kB` (gzip `9.21 kB`)
  - `dist/assets/vendor-react-8RsYBqrR.js`: `163.73 kB` (gzip `53.42 kB`)
  - `dist/assets/index-ARH3Gh3g.js`: `276.76 kB` (gzip `73.76 kB`)
  - `dist/assets/vendor-motion-iUGIJMbY.js`: `115.34 kB` (gzip `38.28 kB`)
  - `dist/assets/vendor-charts-CfmAV6tC.js`: `397.49 kB` (gzip `108.90 kB`)
  - `dist/assets/NetworkSceneCanvas-49kFGdFJ.js`: `4.35 kB` (gzip `2.06 kB`) — *lazy-loaded only on `/network-3d`*
  - `dist/assets/vendor-three-DZrJcjZz.js`: `863.74 kB` (gzip `233.30 kB`) — *lazy-loaded only on `/network-3d`*

### 3D Idle Rendering & Accessibility Code Audit
- **3D Idle Render Defect Found & Fixed:** `NetworkSceneCanvas.tsx` previously kept `frameloop="always"` active whenever any facility had `CRITICAL` risk (constant 60fps loop when idle). Fixed so `frameloop="always"` runs only when `!reducedMotion` AND active animated routes exist; otherwise uses `frameloop="demand"`.
- **WebGL & Motion Fallbacks (Code-Verified):** `SupplyNetwork3D.tsx` detects WebGL support, wraps `<Canvas>` in `WebGLErrorBoundary`, offers a toggle to `NetworkMap2D` (Leaflet), and honors `useReducedMotion()`.
- **Accessibility & Mobile CSS (Code-Verified, Runtime Browser Blocked):** Native `<dialog>.showModal()`, skip link, `<main>`/`<nav>` landmarks, `<caption>`/`<th scope="col">`, `:focus-visible`, `@media (max-width: 960px)` stacking, and `@media (prefers-reduced-motion: reduce)` are implemented in source; live visual inspection at `360px`/`390px`/`768px` remains **BLOCKED** pending Chrome remote debugging.

---

## 6. Database & Migration Verification

### Commands Executed
```powershell
cd backend
.\.venv\Scripts\alembic.exe history
$env:MEDGUARD_DATABASE_URL="postgresql+psycopg2://user:placeholder@localhost:5432/medguard"
.\.venv\Scripts\alembic.exe upgrade head --sql > $null
```
- **Migration Chain:** `<base> -> e9d5ae313dcc (initial_schema) -> 1e24a3a5371b (milestone2_logistics_fields) -> f9bcefa5e1f1 (delivery_otp_expiry)` (**PASS**)
- **PostgreSQL Offline DDL Generation (`PostgresqlImpl`):** Exit code `0` (`SERIAL`, `TIMESTAMP WITH TIME ZONE`, `FOREIGN KEY`, `CHECK`, `UNIQUE` indexes emitted cleanly) (**PASS**).
- **Live PostgreSQL Execution:** **BLOCKED** — local PostgreSQL 18 service is running on port `5432`, but no `medguard` database or credentials are provisioned in `.env`; live `psycopg2` concurrency (`FOR UPDATE`) and migration execution against PostgreSQL were not run.

---

## 7. Prioritized Defects Found & Resolution Status

| Priority | Defect | File(s) | Status |
| :--- | :--- | :--- | :--- |
| **P1 (High)** | Missing handover OTP expiry (`otp_expires_at`) and post-delivery OTP secret cleanup | `operations.py`, `dispatch_service.py`, `config.py`, migration `f9bcefa5e1f1` | **FIXED & TESTED** |
| **P1 (High)** | Near-expiry redistribution could recommend more units than receiving facility can consume before expiry | `redistribution_service.py` | **FIXED & TESTED** |
| **P2 (Medium)** | Digital Twin `_summarize()` omitted partial allocation subtraction and downgraded `<50%` covered shortages | `network_simulation_service.py` | **FIXED** |
| **P2 (Medium)** | Production app startup allowed known insecure dev JWT secret | `main.py` | **FIXED & TESTED** |
| **P3 (Low)** | Three.js `frameloop="always"` stayed active continuously on idle network when critical nodes existed | `NetworkSceneCanvas.tsx` | **FIXED & BUILT** |
| **Open Blocker** | Live Chrome browser E2E, console, WebGL, and mobile (`360px`/`390px`/`768px`) visual checks | N/A | **BLOCKED** (Chrome `DevToolsActivePort` unavailable) |
| **Open Blocker** | Live PostgreSQL migration & `FOR UPDATE` concurrency verification | N/A | **BLOCKED** (No `medguard` DB/credentials provisioned) |

---

## Post-Fix Verification Results

- **Backend Automated Test Suite (`cd backend; .\.venv\Scripts\pytest.exe -v`):**
  - **27 passed, 0 failed** in `21.52s` (1 `starlette.testclient` deprecation warning).
- **Frontend Production Build (`cd frontend; cmd /c "npm run build"`):**
  - `tsc --noEmit` + `vite build`: **Passed** in `11.37s` (0 TypeScript errors).
- **Independent Audit Script (`run_audit.py`):**
  - Re-run after fixes: `stockout_math.exact_match = true`, `exceeds_consumable_before_expiry = false`, `has_otp_expires_at_column = true`, all RBAC/CORS/rate-limit/JWT-expiry checks passing.
