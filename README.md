# MEDGUARD — Healthcare Supply Resilience Intelligence Platform

**Tagline:** *See the failure. Simulate the consequences. Prevent the shortage.*

> **Synthetic Data & Integration Notice:** All healthcare facilities, suppliers, medicine batches, consumption histories, courier locations, and simulation outcomes in this repository are **100% synthetic demonstration data**. All forecasting and scoring engines use transparent deterministic statistical rules (not machine learning). **No connections to real hospitals, government registries, commercial delivery networks, or live GPS APIs are implemented or claimed.**

---

## 1. Problem & Solution

**The Last-Mile Healthcare Crisis:** Primary Health Centres (PHCs), Community Health Centres (CHCs), and district hospitals frequently suffer unexpected stockouts of essential medicines while nearby facilities hold surplus stock or unmonitored expiring batches—and unverified ledger jumps mask true physical availability.

**MEDGUARD** is a supply-resilience decision-support platform built as **one responsive web application** with three RBAC-enforced interfaces (`ADMIN`, `FACILITY_STAFF`, `COURIER`):

- **Admin Command Centre:** Network-wide risk triage, Inventory Truth Engine audit queue, Stockout & Expiry Intelligence, Safe Redistribution & Counterfactual comparisons, Transfer approvals, Courier monitoring, Security Audit Logs, and 3D/2D Digital Twin disruption simulation.
- **Healthcare Facility Portal:** Facility-scoped inventory batches (`CONFIRMED` vs `EXPECTED` vs `AT_RISK`), daily consumption history, physical shelf-count verification, inbound/outbound transfers, and OTP handover generation.
- **Mobile-First Courier Portal:** Zone-only delivery offers prior to acceptance (zero hospital inventory or patient data exposure), race-safe assignment, pickup/in-transit tracking, and 6-digit OTP handover settlement.

---

## 2. Architecture & Technology Stack

- **Backend (`backend/app/`):** Python 3.14, FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic (`a8c4e12f9b10` head), Argon2id password hashing, JWT tokens with server-side `token_version` logout revocation, HMAC-SHA256 + encrypted OTP handovers, and bounded per-IP sliding-window rate limiting.
- **Database (`19` tables including `alembic_version`):** PostgreSQL 18 primary (verified on local isolated PostgreSQL 18.6) with zero-config SQLite fallback for portable tests/development.
- **Frontend (`frontend/src/`):** React 18, TypeScript, Vite, React Three Fiber + Three.js (lazy-loaded 3D network topology with `IntersectionObserver` idle pausing and accessible 2D OpenStreetMap fallback), Recharts, Framer Motion, and WCAG 2.1 AA contrast tokens (`>= 4.5:1`).

---

## 3. Five Major Differentiators

1. **Inventory Truth Engine (`truth_engine.py`):** Validates every batch/transaction against negative stock (`IMPOSSIBLE_STOCK`), duplicate receipts (`DUPLICATE_TRANSACTION`), expiry-before-manufacture (`EXPIRY_CONTRADICTION`), undocumented surges (`UNUSUAL_STOCK_JUMP`, admin-only quarantine release), and stale audits (`STALE_INVENTORY >= 30d`). Unverified/quarantined/stale stock never counts toward transferable or dependable runway inventory.
2. **Confirmed vs. Projected Stockout & Procurement Uncertainty (`stockout_service.py`):** Separates physically verified **Confirmed Runway** from pipeline **Projected Runway**, reconciles POs against receipt transactions without double-counting, flags cancelled/overdue/unshipped POs (`AT_RISK` / `DISRUPTED`), guards against interpreting reporting outages as zero demand, and detects recent upward shifts or verified demand drops.
3. **Expiry & FEFO Intelligence (`expiry_service.py`):** Computes unused units before batch expiry and caps near-expiry redistribution strictly to what the receiving clinic can safely consume before expiration.
4. **Reserve-Protected Smart Redistribution & Privacy-Scoped Dispatch (`redistribution_service.py`, `dispatch_service.py`):** Ranks donor facilities while strictly protecting donor safety stock + lead-time demand, enforcing cold-chain/controlled certifications, locking concurrent transfer approvals/courier acceptances atomically (`SELECT ... FOR UPDATE OF ...`), and redacting sensitive addresses/hospital stock from unassigned couriers.
5. **Counterfactual Decision Simulator & Supply Network Digital Twin (`counterfactual_service.py`, `network_simulation_service.py`):** Compares `DO_NOTHING`, `REDISTRIBUTE`, `PROCURE`, and `HYBRID` over a 14-day horizon with sensitivity disclosures, and simulates network-wide shocks (`DEMAND_SPIKE`, `SUPPLIER_DELAY`, `WAREHOUSE_DISRUPTION`, `MEDICINE_UNAVAILABLE`, `MULTI_FACILITY_SHORTAGE`).

---

## 4. Setup & Launch Instructions

### Option A: Restarting the Isolated Local PostgreSQL 18.6 Verification Cluster (Port `55432`)

During deployment verification, the system PostgreSQL service on `:5432` remained untouched (`scram-sha-256` without stored superuser credentials). An isolated local PostgreSQL 18.6 cluster was provisioned under the workspace verification scratch directory (`pg18_medguard`) on `127.0.0.1:55432` with least-privilege roles:
- `medguard_app` (`NOCREATEDB`, owns `medguard_verify` and `medguard_test` for Alembic migrations)
- `medguard_runtime` (`NOCREATEDB`, DML-only role with no `CREATE`/`DROP` table privileges)
- Connection settings are stored in gitignored `backend/.env` (`MEDGUARD_DATABASE_URL` and `MEDGUARD_RUNTIME_DATABASE_URL`).

To restart the isolated cluster on port `55432` before launching the backend:
```powershell
$pgData = "C:\Users\USER\.gemini\antigravity\brain\02998a2d-1f7b-478c-9b78-4df06a64d2d8\scratch\pg18_medguard"
& "C:\Program Files\PostgreSQL\18\bin\pg_ctl.exe" -D $pgData -l "$pgData\pg18.log" -o "-p 55432" start
```
To stop it cleanly when finished:
```powershell
& "C:\Program Files\PostgreSQL\18\bin\pg_ctl.exe" -D $pgData stop
```
*(Or remove/comment `MEDGUARD_DATABASE_URL` in `backend/.env` to run zero-config against local SQLite `medguard_dev.db`, or use `docker compose up -d` where Docker is running.)*

### Option B: Launch Backend & Frontend

```powershell
# Terminal 1 — Backend (from repo root)
cd backend
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\python.exe scripts\seed.py
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000

# Terminal 2 — Frontend (from repo root)
cd frontend
cmd /c "npm run dev -- --host 127.0.0.1 --port 5173"
```
Open `http://127.0.0.1:5173` (Vite proxies `/api` and `/health` to `http://127.0.0.1:8000`).

**Synthetic Demo Accounts** (password: `MedGuard#Demo2026`):
- Admin: `admin@medguard.demo`
- Facility Staff: `staff.phceast@medguard.demo`, `staff.dhnorth@medguard.demo`, `staff.chcwest@medguard.demo`, `staff.phcsouth@medguard.demo`
- Couriers: `courier.arjun@medguard.demo`, `courier.meera@medguard.demo`, `courier.ravi@medguard.demo`

---

## 5. Verification Evidence & Honest Limitations

- **PostgreSQL 18.6 (`127.0.0.1:55432`):** Clean migrations + staged upgrade + full downgrade/upgrade cycle (**PASS**); `49/49` selected pytest suite (**PASS**); multi-session concurrency races (`[200, 409]` courier accept, `[200, 409]` transfer reserve, atomic OTP attempts = `4`, logout `401` revocation) (**PASS**). Existing system PostgreSQL on `:5432` remains **BLOCKED** (requires owner credentials).
- **SQLite Suite:** `54/54` backend tests including `test_milestone4_5_remediation.py` (**PASS**).
- **Frontend Build & Multi-Viewport Browser QA:** `tsc --noEmit && vite build` (**PASS**); Chrome Playwright across `10` routes × `4` viewports (`1440px`, `768px`, `390px`, `360px`) passed with `0` console/page/API errors, `0px` horizontal overflow, `0` hidden-sidebar tabbables, working 3D WebGL + 2D map fallback, reduced-motion support, and Digital Twin simulation. Multi-step interactive UI click-through of courier handover DOM buttons remains **NOT TESTED** in Playwright (verified via backend API concurrency tests).
- **Limitations:** Synthetic datasets only (`M45_DEDUP_BALANCED` achieves `0.80` Precision / `0.80` Recall / `0.80` F1 across 60 class-balanced ledgers; unannounced future demand rebounds remain fundamentally unpredictable); single-process in-memory rate-limit buckets; **this prototype is not production-ready without external KMS secret rotation, Redis rate limiting, and real clinical governance validation.**

See [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md) for the 3-minute live walkthrough and [`audits/FINAL_DEPLOYMENT_VERIFICATION.md`](audits/FINAL_DEPLOYMENT_VERIFICATION.md) / [`audits/FINAL_SUBMISSION_CHECKLIST.md`](audits/FINAL_SUBMISSION_CHECKLIST.md) for full audit evidence.
