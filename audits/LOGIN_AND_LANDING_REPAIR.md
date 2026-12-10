# MEDGUARD: Login Repair & Landing Page Simplification Report

**Date:** 2026-12-10  
**Workspace:** `C:\Users\USER\Downloads\medgaurd`  
**Status:** Login working across all three roles (`ADMIN`, `FACILITY_STAFF`, `COURIER`); pre-login landing page simplified and responsive across `1440px`, `768px`, `390px`, and `360px`.

---

## 1. Login Failure Root Cause & Resolution

### Observed Browser Symptom & Network Evidence
Before fixes were applied, opening `http://127.0.0.1:5173/login` in headless Chrome via Playwright (`repro_login.mjs`) and submitting any valid demo login produced:

- **Request:** `POST http://127.0.0.1:5173/api/v1/auth/login` (proxied by Vite on `:5173` to Uvicorn on `127.0.0.1:8000`)
- **HTTP Status:** `500 Internal Server Error`
- **Response Body:** `{"detail":"An unexpected internal error occurred."}`
- **Browser Console Error:** `Failed to load resource: the server responded with a status of 500 (Internal Server Error)`
- **Visible UI Error (`[role="alert"]`):** `An unexpected internal error occurred.`
- **Backend `/health` Status (at time of failure):** `500 {"detail":"An unexpected internal error occurred."}`

### Exact Root Cause
1. **Stopped Verification Database Configured in Active `backend/.env`:** During the prior submission freeze check, gitignored `backend/.env` remained pointed at the temporary isolated PostgreSQL 18.6 verification cluster on `127.0.0.1:55432` (`medguard_verify`), which was shut down cleanly after verification completed (`server stopped`, nothing listening on port `55432`). When the standalone Uvicorn server (`127.0.0.1:8000`) queried the `users` table during `/api/v1/auth/login` (and `SELECT 1` during `/health`), SQLAlchemy raised `OperationalError`.
2. **Opaque HTTP 500 Fallback Masking DB Outages:** `backend/app/main.py` had only a catch-all `@app.exception_handler(Exception)` returning `500 {"detail": "An unexpected internal error occurred."}`, and `backend/app/api/routes/health.py` did not catch `SQLAlchemyError`, causing any database outage to appear to the frontend user as an opaque unexpected internal error instead of an actionable `503` service-unavailable error.

### Fix Applied (Preserving Auth Security & PostgreSQL Setup)
1. **Preserved PostgreSQL Config & Restored Persistent Local Database:**
   - Backed up the isolated PostgreSQL `:55432` settings to gitignored `backend/.env.postgres` (`medguard_verify` untouched).
   - Configured active gitignored `backend/.env` for persistent local development using `MEDGUARD_ENV=development` and `MEDGUARD_DATABASE_URL=sqlite:///./medguard_dev.db`.
   - Executed `alembic upgrade head` (`a8c4e12f9b10`) and `scripts/seed.py` against `backend/medguard_dev.db`.
   - Verified with PostgreSQL `:55432` stopped (`server stopped`) that the running backend (`127.0.0.1:8000`) returns `HTTP 200 {"status":"ok","service":"MEDGUARD","environment":"development","database":"connected"}`.
2. **Actionable HTTP `503` Handling on Database Outages:**
   - Updated [`backend/app/main.py`](../backend/app/main.py#L53-L60) to handle SQLAlchemy `OperationalError` with `HTTP 503`: `{"detail": "Database service is currently unavailable. Start PostgreSQL or verify MEDGUARD_DATABASE_URL."}`.
   - Updated [`backend/app/api/routes/health.py`](../backend/app/api/routes/health.py) to catch `SQLAlchemyError` and return `HTTP 503` (`status: "degraded"`, `database: "unavailable"`).
   - Authentication, Argon2id password verification, JWT `token_version` revocation, and RBAC logic remain unchanged.

---

## 2. Files Changed

| File | Purpose of Change |
| --- | --- |
| [`backend/app/main.py`](../backend/app/main.py) | Added `@app.exception_handler(OperationalError)` returning sanitized `HTTP 503` instead of opaque `500` when the configured database is unreachable. |
| [`backend/app/api/routes/health.py`](../backend/app/api/routes/health.py) | Added `SQLAlchemyError` guard returning `HTTP 503` degraded health payload when database connectivity fails. |
| [`frontend/src/pages/LandingPage.tsx`](../frontend/src/pages/LandingPage.tsx) | Simplified above-the-fold pre-login hero copy, kept primary (`Explore the Network`) and secondary (`Sign in`) CTAs, concise 3-pill differentiator strip, single network illustration, and moved PIP mascot + module cards + portal summaries below the first screen (`#network-overview`). |
| `backend/.env` / `backend/.env.postgres` *(gitignored local config)* | Pointed local active `.env` to persistent `sqlite:///./medguard_dev.db` while preserving the `:55432` PostgreSQL 18.6 verification configuration in `.env.postgres`. |

---

## 3. Demo Credentials Documentation Location

Demo user identifiers and documentation live in:
- [`README.md`](../README.md#L74-L78) (`Section 4: Setup & Launch Instructions — Synthetic Demo Accounts`)
- [`frontend/src/pages/LoginPage.tsx`](../frontend/src/pages/LoginPage.tsx#L8-L14) (`DEMO_ACCOUNTS` quick-fill selectors with emails; password documented locally in `README.md` and `backend/app/services/seed_service.py` — intentionally omitted from this report)

---

## 4. Live Chrome Browser Verification Evidence (Playwright)

Executed `verify_repair.mjs` against live `http://127.0.0.1:5173` (Vite) -> `http://127.0.0.1:8000` (Uvicorn on `medguard_dev.db`, PostgreSQL `:55432` stopped):

### Role Logins, RBAC Enforcement, Invalid Credentials & Logout

| Test Case | Persona / Route | Login Status | Post-Login Route & Heading | Cross-Role RBAC Guard | Logout Status & Route | Console / Unexpected HTTP Errors |
| --- | --- | --- | --- | --- | --- | --- |
| Admin login | `Command Admin` (`admin@medguard.demo`) | `200` | `/admin` — `Admin Command Centre` | `/courier` blocked back to `/admin` | `200` -> `/login` | `0` |
| Facility login | `Eastside PHC Staff` (`staff.phceast@medguard.demo`) | `200` | `/facility` — `Eastside Primary Health Centre [SYNTHETIC]` | `/admin` blocked back to `/facility` | `200` -> `/login` | `0` |
| Courier login | `Courier (Cold-Chain)` (`courier.arjun@medguard.demo`) | `200` | `/courier` — `Courier Dispatch Portal` | `/admin` blocked back to `/courier` | `200` -> `/login` | `0` |
| Invalid password | `admin@medguard.demo` + bad password | `401` | Stayed on `/login`; alert `"Invalid email or password."` | N/A | N/A | Expected `401` only |

---

## 5. Before vs. After Landing Page Changes

- **Before:** Dense above-the-fold text blocks, badge clusters, and module cards competed for visual attention on initial load.
- **After ([`frontend/src/pages/LandingPage.tsx`](../frontend/src/pages/LandingPage.tsx)):**
  - Single header with brand mark (`MEDGUARD — Healthcare Supply Resilience Intelligence`), `Synthetic Demo Data Only` notice pill, and `Sign in` button.
  - First-screen hero focused cleanly on:
    - Three concise differentiator labels: `Truth-Gated Inventory`, `Reserve-Safe Transfers`, `Digital Twin Simulation`
    - Headline: `"Prevent medicine shortages before they happen."`
    - One concise supporting sentence: `"Detect inventory risks, simulate supply disruptions, and coordinate safer redistribution across healthcare facilities."`
    - Two clear CTAs: Primary `Explore the Network` (`#network-overview`) and Secondary `Sign in` (`/login`)
    - One visual composition (`LandingNetworkIllustration`) depicting hub-to-hospital/PHC transfer routing and OTP-verified handover.
  - PIP mascot guidance banner, four core capability summaries, and three role portal cards placed cleanly below the fold in `#network-overview`.

### Multi-Viewport Landing Page QA

| Viewport | `scrollWidth / clientWidth` | Horizontal Overflow | `h1` Rendered | Console Errors | Failed HTTP Requests | Screenshot Artifact |
| --- | --- | --- | --- | --- | --- | --- |
| `1440x900` | `1440 / 1440` | No (`false`) | `Prevent medicine shortages before they happen.` | `0` | `0` | [`landing-1440.png`](../artifacts/landing-qa/landing-1440.png) / [`landing-1440-full.png`](../artifacts/landing-qa/landing-1440-full.png) |
| `768x1024` | `768 / 768` | No (`false`) | `Prevent medicine shortages before they happen.` | `0` | `0` | [`landing-768.png`](../artifacts/landing-qa/landing-768.png) |
| `390x844` | `390 / 390` | No (`false`) | `Prevent medicine shortages before they happen.` | `0` | `0` | [`landing-390.png`](../artifacts/landing-qa/landing-390.png) / [`landing-390-full.png`](../artifacts/landing-qa/landing-390-full.png) |
| `360x800` | `360 / 360` | No (`false`) | `Prevent medicine shortages before they happen.` | `0` | `0` | [`landing-360.png`](../artifacts/landing-qa/landing-360.png) |

---

## 6. Automated Regression, Build & Hygiene Verification

- **Database-Unavailable `503` Regression Check (`FastAPI TestClient`):** Raising SQLAlchemy `OperationalError` from `get_db` returned `503 {'detail': 'Database service is currently unavailable. Start PostgreSQL or verify MEDGUARD_DATABASE_URL.'}` on both `GET /health` and `POST /api/v1/auth/login` (**PASS**).
- **Backend Test Suite (`backend\.venv\Scripts\python.exe -m pytest -v`):** **`54 passed, 7 warnings in 42.25s`** (**PASS**).
- **Frontend TypeScript & Production Build (`npm.cmd run build`):** `tsc --noEmit && vite build` transformed `3141` modules cleanly (`built in 12.87s`, zero TypeScript errors) (**PASS**).
- **Git Secret/Artifact Check (`git status --short`):** `.env`, `.env.postgres`, and `medguard_dev.db` remain gitignored; only intended source files (`backend/app/main.py`, `backend/app/api/routes/health.py`, `frontend/src/pages/LandingPage.tsx`) plus QA artifacts/audit report appear.

---

## 7. Remaining Limitations & Operational Notes

- **Switching Back to PostgreSQL `55432`:** Local development currently points `backend/.env` at `sqlite:///./medguard_dev.db` so Uvicorn runs reliably out of the box without a manual database daemon start. To run against the isolated PostgreSQL 18.6 verification cluster (`medguard_verify`), start the `pg18_medguard` cluster on port `55432` per [`README.md`](../README.md#L48-L52) and point `backend/.env` to the preserved configuration in gitignored `backend/.env.postgres`.
- **Scope:** All facilities, medicine stocks, and courier dispatch states remain synthetic demonstration records (`Synthetic Demo Data Only`).
