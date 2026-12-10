# MEDGUARD — Final Deployment Verification Report

**Date:** 2026-12-10  
**Workspace:** `c:\Users\USER\Downloads\medgaurd`  
**Disclaimer:** All healthcare facilities, medicines, batches, suppliers, couriers, and benchmark scenarios in MEDGUARD are synthetic demonstration data. No production deployment readiness or external system connectivity is claimed.

---

## 1. Overall Verification Matrix

| Verification Area | Status | Environment / Target | Evidence Summary |
| --- | --- | --- | --- |
| Existing system PostgreSQL (`:5432`) | **BLOCKED** | `postgresql-x64-18` (`127.0.0.1:5432`) | Enforces `scram-sha-256`; no `pgpass.conf` or `MEDGUARD_DATABASE_URL` configured; MCP role `mcp_readonly` lacks `CREATEDB`/`CREATEROLE` (`smart_agriculture` DB); Docker Desktop daemon stopped. Left completely unmodified. |
| Isolated PostgreSQL 18.6 cluster (`:55432`) | **PASS** | `PostgreSQL 18.6` (`127.0.0.1:55432`, `scram-sha-256`) | Initialized via official `initdb.exe` + `postgres.exe`; created role `medguard_app` (`LOGIN CREATEDB`) and DBs `medguard_verify` & `medguard_test`; configured `.gitignore`d `backend/.env` without logging credentials. |
| Alembic Migrations (PostgreSQL 18.6) | **PASS** | `medguard_verify` & `medguard_test` (`PostgresqlImpl`) | Clean initial -> `a8c4e12f9b10 (head)`, staged upgrade (`e9d5ae313dcc -> 1e24a3a5371b -> head`), and `downgrade base -> upgrade head`: 19 tables, 38 FKs, 48 indexes, 5 unique constraints, 21 server defaults. |
| PostgreSQL Backend Pytest Suite | **PASS** | PostgreSQL 18.6 (`medguard_test`) | **49 passed, 5 deselected in 44.30s** (`conftest` wired via `MEDGUARD_TEST_DATABASE_URL`; 5 SQLite-file tests explicitly deselected). |
| PostgreSQL Multi-Session Concurrency & Auth | **PASS** | PostgreSQL 18.6 (`medguard_test`, 2–4 worker threads) | Concurrent courier accept `[200, 409]`; concurrent transfer approval surplus guard `[200, 409]`; atomic OTP attempts (`otp_attempts == 4`); `/api/v1/auth/logout` revocation (`401` after logout). |
| SQLite Backend Pytest Suite | **PASS** | Isolated SQLite per test | **54 passed, 7 warnings in 38.91s** (0 failed, 0 skipped) after all final code edits. |
| Browser QA (`1440px`, `768px`, `390px`, `360px`) | **PASS** | Chrome + `playwright-core` against live Postgres-backed FastAPI + Vite | 10 routes × 4 viewports (40 checks): `0` console/page/API errors, `0px` horizontal overflow, `0` hidden-sidebar tabbables, `0` broken images, `h1=1` per view, WebGL 3D + 2D fallback + reduced-motion + Digital Twin simulation + logout `200` + RBAC guard + modal `<h2` all verified. |
| Interactive Courier UI Handover Button Clicks | **NOT TESTED** | Playwright UI | Courier portal mobile rendering, zero overflow, and pre-acceptance privacy passed in Playwright; full multi-step UI click-through (accept -> pickup -> OTP handover form) was exercised via backend PostgreSQL/SQLite API concurrency tests rather than UI DOM automation. |
| Frontend TypeScript & Production Build | **PASS** | `tsc --noEmit && vite build` | `✓ 3141 modules transformed.`, `✓ built in 12.93s` after final `FacilityPortalPage.tsx` fix. |
| Production Readiness | **NOT VERIFIED** | Deployment target | Local prototype verification only; synthetic seed data, single-node rate-limit buckets, local JWT dev secret in `.env` fallback. |

---

## 2. Critical Defects Discovered & Fixed During Verification

1. **PostgreSQL Row-Lock Crash (`FOR UPDATE` + `LEFT OUTER JOIN`) — `dispatch_service.py` (CRITICAL)**
   - **Discovery:** Running multi-session concurrency on real PostgreSQL 18.6 immediately raised `psycopg2.errors.FeatureNotSupported: FOR UPDATE cannot be applied to the nullable side of an outer join` during `review_transfer_request` (SQLite ignores `.with_for_update()` as a no-op, masking this bug throughout Milestones 1–4.5).
   - **Fix:** Updated all 6 `joinedload(...)` + `.with_for_update()` queries in `backend/app/services/dispatch_service.py` (`review_transfer_request`, `confirm_delivery_with_otp`, `cancel_delivery_job`, `fail_delivery_job`, `reassign_delivery_job`) to lock only the primary non-nullable table via `.with_for_update(of=TransferRequest)`, `.with_for_update(of=InventoryRecord)`, and `.with_for_update(of=DeliveryJob)`.
   - **Verification:** `49/49` PostgreSQL pytest cases and `pg_concurrency_check.py` passed after the fix, and `54/54` SQLite pytest cases passed after the fix.

2. **Redundant Double-Fetch Mount Loop — `FacilityPortalPage.tsx` (MEDIUM)**
   - **Discovery:** Browser QA caught `Verify Shelf Count` momentarily unmounting after initial render because `loadFacilityData` depended on `selectedMedId` while calling `setSelectedMedId(String(inv[0].medicine_id))`, causing an immediate duplicate batch of 7 API calls and loading-panel flash on mount.
   - **Fix:** Switched `frontend/src/pages/FacilityPortalPage.tsx` to functional state update `setSelectedMedId((prev) => prev || String(inv[0].medicine_id))` with `[]` `useCallback` dependencies.
   - **Verification:** Re-ran Playwright QA (`modalH2Single: true`, `verifyBtnCount: 4`, `openDialogs: 1`, `modalH1: 0`, `modalH2: 1`) and `npm run build` (`✓ built in 12.93s`).

---

## 3. PostgreSQL Configuration & Schema Verification Details

- **Role & Databases Created (no passwords logged):**
  - Role: `medguard_app` (`LOGIN CREATEDB`, `scram-sha-256` authenticated)
  - Verification DB (migrated & seeded for live UI): `medguard_verify`
  - Test DB (migrated, downgraded, upgraded & wiped per test): `medguard_test`
  - Environment config written to gitignored `backend/.env` (`MEDGUARD_DATABASE_URL` pointing to `127.0.0.1:55432/medguard_verify`). Existing `.env.example` untouched; system `:5432` `smart_agriculture` database untouched.
- **Schema Verified via SQLAlchemy `inspect()` on `medguard_verify` (`a8c4e12f9b10`):**
  - **19 tables:** `alembic_version`, `audit_logs`, `consumption_history`, `courier_profiles`, `delivery_jobs`, `delivery_status_events`, `healthcare_facilities`, `inventory_records`, `inventory_transactions`, `inventory_validation_issues`, `medicine_batches`, `medicines`, `procurement_orders`, `roles`, `simulation_scenarios`, `suppliers`, `transfer_approvals`, `transfer_requests`, `users`
  - **Constraints & Indexes:** `38` foreign keys, `48` indexes, `5` unique constraints, `21` server defaults (explicitly confirming `delivery_jobs.rejected_courier_ids_json = '[]'::text`, `delivery_jobs.reassignment_count = 0`, and `users.token_version = 1`).
- **PostgreSQL Opt-In Test Hook:** Added optional `MEDGUARD_TEST_DATABASE_URL` support in `backend/tests/conftest.py` so automated test runs target PostgreSQL without breaking default zero-config SQLite testing.

---

## 4. Browser QA & Accessibility Metrics (`1440px`, `768px`, `390px`, `360px`)

Executed headless Chrome (`C:\Program Files\Google\Chrome\Application\chrome.exe`) via isolated `playwright-core` against live PostgreSQL-backed `uvicorn` (`127.0.0.1:8000`) and Vite (`127.0.0.1:5173`):

- **Console errors:** `0` (`[]`)
- **Uncaught page errors:** `0` (`[]`)
- **Unexpected API HTTP >= 400 responses:** `0` (`[]`)
- **Horizontal overflow (`scrollWidth - innerWidth`) across all 10 tested routes × 4 viewports (40 checks):** `0px` (`landing`, `login`, `admin_dashboard`, `truth_engine`, `intelligence`, `redistribution`, `transfers`, `network_digital_twin`, `facility_portal`, `courier_portal`)
- **Accessibility & Interactive Checks:**
  - `login_form_a11y`: `aria-invalid="true"` count = `2`, `[role="alert"]` count = `2` on invalid submit
  - `mobile_drawer_a11y`: `aria-expanded` toggled `true -> false` cleanly on `Escape`; closed `.sidebar` exposed `0` tabbable elements (`hiddenSidebarTabbables = 0`)
  - `facility_portal`: single `<h1>`, `Tab` keyboard focus moved cleanly (`activeFocusTag: "A"`), Verify `<dialog[open]>` rendered single `<h2>` and `0` `<h1>`, non-admin staff redirected away from `/admin`
  - `network_digital_twin`: `prefers-reduced-motion: reduce` supported, Three.js `<canvas>` rendered via WebGL, `Switch to 2D Accessible Map` active, Digital Twin scenario form executed cleanly (`Shock Impact` / `Baseline` DOM rendered)
  - `logout`: `POST /api/v1/auth/logout` returned `HTTP 200` and redirected to `/login`
  - `courier_portal`: rendered cleanly down to `360px` (`0px` overflow) with unrelated facility inventory (`Paracetamol 500mg`) hidden

---

## 5. Exact Reproducibility Commands

```powershell
# 1. SQLite full backend suite (54 tests)
c:\Users\USER\Downloads\medgaurd\backend\.venv\Scripts\pytest.exe -v

# 2. PostgreSQL migrations & schema check (with PostgreSQL running and backend/.env configured)
cd c:\Users\USER\Downloads\medgaurd\backend
.\.venv\Scripts\alembic.exe upgrade head

# 3. PostgreSQL backend test suite (set MEDGUARD_TEST_DATABASE_URL to dedicated PostgreSQL test DB)
$env:MEDGUARD_TEST_DATABASE_URL = "<postgresql+psycopg2://...>"
c:\Users\USER\Downloads\medgaurd\backend\.venv\Scripts\pytest.exe -v `
  -k "not test_alembic_upgrade_and_downgrade_cycle_on_sqlite and not test_eva06_alembic_cycle_with_token_version_and_bounded_proxy_rate_limiter and not test_concurrent_courier_acceptance_allows_only_one_winner and not test_competing_and_concurrent_transfers_cannot_breach_protected_reserve and not test_eva04_logout_revokes_jwt_and_atomic_otp_attempts_under_concurrency"

# 4. Frontend TypeScript check & production build
cmd /c "cd /d c:\Users\USER\Downloads\medgaurd\frontend && npm run build"
```
