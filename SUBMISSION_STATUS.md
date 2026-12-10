# MEDGUARD — Final Submission Status

**Tagline:** *See the failure. Simulate the consequences. Prevent the shortage.*

> **Synthetic Data Notice:** All facilities, medicine batches, consumption logs, courier positions, and simulation outputs are 100% synthetic demonstration data. Forecasting and dispatch decisions use transparent deterministic rules (not machine learning).

---

## 1. Project Overview

MEDGUARD is a single responsive web application with three role-scoped portals (`ADMIN`, `FACILITY_STAFF`, `COURIER`) built on FastAPI, SQLAlchemy/Alembic, React, TypeScript, Vite, Recharts, Leaflet, and Three.js (`@react-three/fiber`):

- **Admin Command Centre (`/admin`):** Network risk triage (`Urgent Alerts`, `No Data` visibility), Inventory Truth Engine quarantine flags (`/truth-engine`), Stockout & Expiry FEFO Intelligence (`/intelligence`), Reserve-Protected Redistribution & 4-Strategy Counterfactual Simulator (`/redistribution`), Transfer Dispatch Approvals (`/transfers`), Audit Logs (`/audit-logs`), and Interactive 3D/2D Digital Twin (`/network-3d`).
- **Healthcare Facility Portal (`/facility`):** Facility-scoped confirmed vs. pipeline stock, physical verification, transfer requests, and handover OTP inspection.
- **Mobile-First Courier Portal (`/courier`):** Zone-only delivery offers prior to acceptance (hospital stock and patient data redacted), race-safe acceptance, and 6-digit OTP settlement.

---

## 2. Verified Test & Build Status

- **Backend Pytest Suite (`backend\.venv\Scripts\python.exe -m pytest -v`):** **`58 passed, 7 warnings`** (covering RBAC isolation, OTP lockout/replay, atomic courier/transfer locking, Truth Engine validation checks, FEFO/safety-stock invariants, counterfactual & Digital Twin differentiation, and clean seed reset).
- **Frontend Production Build (`npm.cmd run build` — `tsc --noEmit && vite build`):** **PASS** (`3141` modules transformed cleanly, `0` TypeScript errors).
- **Production Build Playwright QA (`http://127.0.0.1:4173`):**
  - All 3 roles (`ADMIN`, `FACILITY_STAFF`, `COURIER`) signed in, routed correctly, and logged out cleanly (`0` console/page/API errors).
  - All 5 core Admin demo pages (`/admin`, `/truth-engine`, `/redistribution`, `/intelligence`, `/network-3d`) loaded cleanly with Three.js WebGL `<canvas>` active (`0` console errors, `0` failed requests).
  - Both Digital Twin scenarios (`DEMAND_SPIKE`: `521 -> 989` shortage units; `SUPPLIER_DELAY`: `521 -> 911` shortage units) matched API responses on screen.
  - WebGL-disabled Chromium fallback (`--disable-webgl`) switched cleanly to Accessible 2D OpenStreetMap with accurate status copy.
  - Responsive layouts (`1440px`, `768px`, `390px`, `360px` × 5 routes) passed with `0` horizontal overflows (`20/20`).
- **Clean Single Dev Verification (`vite --port 5175 --strictPort` with isolated `VITE_CACHE_DIR`):** `0` HTTP `504` errors, `0` console/page errors, Three.js `<canvas>` rendered (`653 × 458px`).

---

## 3. Demo Startup Instructions (Production Build Recommended)

### Terminal 1 — FastAPI Backend (`http://127.0.0.1:8000`)
Active local config (`backend/.env`) points to the seeded SQLite demo database (`backend/medguard_dev.db`, `5` facilities, `8` users, `3` intentional open Truth Engine issues).
```powershell
cd C:\Users\USER\Downloads\medgaurd\backend
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
```
*(Optional: to reset local demo data cleanly before a live demo, run `.\.venv\Scripts\python.exe scripts\seed.py --reset-demo`.)*

### Terminal 2 — Frontend Production Preview (`http://127.0.0.1:4173`)
```powershell
cd C:\Users\USER\Downloads\medgaurd\frontend
npm.cmd run build
.\node_modules\.bin\vite.cmd preview --host 127.0.0.1 --port 4173 --strictPort
```
Open **`http://127.0.0.1:4173`** in Chrome (Vite proxies `/api` and `/health` to `http://127.0.0.1:8000`).

---

## 4. Demo Account Instructions

All three demo roles are seeded in `backend/medguard_dev.db` and quick-selectable via the persona buttons on `/login`:

- **Admin Command Centre:** `admin@medguard.demo`
- **Facility Staff (Shortage & Verification Clinic):** `staff.phceast@medguard.demo` (plus `staff.dhnorth@medguard.demo`, `staff.chcwest@medguard.demo`, `staff.phcsouth@medguard.demo`)
- **Courier Dispatch:** `courier.arjun@medguard.demo` (Cold-Chain Van; also `courier.meera@medguard.demo`, `courier.ravi@medguard.demo`)

For the demo password, see local [`README.md`](README.md#L74) (`DEFAULT_DEMO_PASSWORD` in [`backend/app/services/seed_service.py`](backend/app/services/seed_service.py))—intentionally omitted here. You can customize it locally when seeding via `seed_synthetic_network(db, demo_password=...)`.

---

## 5. Known Limitations

- **Synthetic Data Only:** No live hospital EHR, government registry, GPS feed, or commercial courier integration exists.
- **SQLite Default Runtime / PostgreSQL Mode:** Live demo runs against local SQLite (`medguard_dev.db`); PostgreSQL 18.6 was verified in isolated cluster testing on `:55432` ([`README.md`](README.md#L41-L58)) and requires starting that cluster manually if selected.
- **Duplicate Host Vite Terminals (`:5173` / `:5174`):** If two `vite` dev processes run simultaneously in `frontend/`, they race on `node_modules/.vite`; use production `vite preview` (`:4173`) or ensure only one dev process runs (`server.strictPort: true` prevents silent secondary port fallback).

---

## 6. GitHub Publication Status

- **Branch & History:** `main` at commit `c976fd5` (`docs: add GitHub publication audit report`, parent `48114ea`).
- **Working Tree:** **Uncommitted local changes exist** (`15` modified source/config files, `backend/tests/test_milestone4_6_product_remediation.py`, audit reports under `audits/`, Playwright screenshots under `artifacts/`). Nothing is staged; `.env`, `.env.postgres`, `medguard_dev.db`, `.venv/`, `node_modules/`, and `dist/` are verified ignored by `.gitignore`.
- **Remote & CLI Blocker:** No Git remote (`origin`) is configured, and `gh` CLI is not installed on this machine, so repository creation and push must be completed interactively.
