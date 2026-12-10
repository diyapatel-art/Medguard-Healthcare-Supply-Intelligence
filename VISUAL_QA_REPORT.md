# MEDGUARD — Automated Visual QA & Interaction Audit Report

**Environment:**
- Frontend: Vite (`http://127.0.0.1:5178/`) with React 19 + TypeScript (`StrictMode`)
- Backend: FastAPI (`uvicorn` on `http://127.0.0.1:8010`, SQLite local database `medguard_dev.db`)
- Browser Automation: Playwright `1.65.3` driving Chromium (`C:\Program Files\Google\Chrome\Application\chrome.exe`)
- Viewports Tested: `1440×900` (desktop), `768×1024` (tablet), `390×844` (mobile), `360×844` (compact mobile)
- Screenshot Archive: `artifacts/visual-qa/` (40 full-page PNG captures across 10 routes × 4 viewports)

---

## 1. Executive Summary

The warm light visual redesign (`#F3EBDD` cream canvas, `#FBF9F4` ivory surfaces, `#FFFFFF` cards, `#343B35` charcoal ink, `#829C83` sage green, `#76A6A0` soft teal) is visually cohesive, legible, and responsive across all 40 captured `(route, viewport)` checks after fixing defects discovered during QA.

| Metric | Final QA Result |
| --- | --- |
| Full-page captures | **40 / 40** (`10 routes × 4 viewports`) |
| Horizontal overflow (`scrollWidth > innerWidth`) | **0 / 40** |
| Broken images (`naturalWidth === 0`) | **0** |
| Console errors (excluding deliberate `422` negative test) | **0** |
| Uncaught page errors | **0** |
| Failed network requests (`>= 400`, excl. deliberate `422`) | **0** |
| Interactive E2E checks (Admin, Facility, Courier OTP, 3D Twin, WebGL fallback, Reduced Motion) | **All Passed** |
| Post-fix Backend `pytest` | **27 / 27 passed** (`backend/.venv/Scripts/pytest.exe -v`) |
| Post-fix Frontend Production Build | **Passed** (`tsc --noEmit && vite build`, 0 errors) |

---

## 2. Defects Found & Fixed During QA

1. **`/auth/me` shared login brute-force rate limit (`429 Too Many Requests`)** — *High*
   - **Finding:** `backend/app/core/rate_limit.py` applied the `30/min` `auth` rate limit to every `/api/v1/auth/*` path including `GET /api/v1/auth/me`, causing spurious `429` responses during rapid route switching under React `StrictMode`. Meanwhile, `frontend/src/context/AuthContext.tsx` cleared `sessionStorage` on any `.me()` failure, logging active users out on transient `429` errors.
   - **Fix:** Scoped `auth` bucket strictly to `POST /api/v1/auth/login` in `backend/app/core/rate_limit.py` and restricted session clearing in `frontend/src/context/AuthContext.tsx` to `401 Unauthorized` responses.

2. **`360px`/`390px` horizontal overflow caused by hidden Recharts tooltip wrapper & table cards** — *High*
   - **Finding:** `/intelligence` reported `scrollWidth: 450` at `390px` and `360px` viewports because Recharts' hidden `.recharts-tooltip-wrapper` stayed positioned out-of-bounds (`right: 450px`) and flex/grid cards lacked `min-width: 0; max-width: 100%;` constraints.
   - **Fix:** Added `min-width: 0; max-width: 100%;` to `.card`, `.card-ivory`, grid children, and `.table-wrap` plus `.recharts-wrapper { overflow: hidden; max-width: 100%; }` in `frontend/src/styles/global.css`, and added `flexWrap: 'wrap'` on the `role="tablist"` container in `frontend/src/pages/IntelligencePage.tsx`. Re-verified `scrollWidth === innerWidth` across all 40 captures.

3. **Missing `/favicon.ico` 404 console error** — *Medium*
   - **Finding:** Initial document load emitted a browser console `404 (Not Found)` error due to no `<link rel="icon">` declared in `frontend/index.html`.
   - **Fix:** Added an inline SVG MEDGUARD shield favicon data URI in `frontend/index.html`. Verified `console_errors: []`.

4. **Literal LaTeX notation (`($\sigma$)`) and tight SVG node label on Landing Page** — *Low*
   - **Finding:** `frontend/src/pages/LandingPage.tsx` rendered literal `($\sigma$)` text in the Predictive Stockout card, and `"Protected Transfer"` sat tightly against the right border of the `Rural PHC` node in `frontend/src/components/illustrations/MedicalIcons.tsx`.
   - **Fix:** Replaced `($\sigma$)` with Unicode `(σ)` and widened the `Rural PHC` SVG box from `146` to `166` (`translate(332, 224)`). Verified cleanly in `artifacts/visual-qa/landing_1440px.png`.

5. **WebGL-disabled 2D fallback initial render & redundant toggle button** — *Low*
   - **Finding:** `frontend/src/components/three/SupplyNetwork3D.tsx` initialized `webglReady` to `true` before `useEffect`, briefly mounting the 3D canvas before fallback, and continued displaying `"Switch to 2D Accessible Map"` even when WebGL was unavailable.
   - **Fix:** Initialized `useState<boolean>(() => detectWebGL())` lazily, rendered explicit `"WebGL unavailable — Accessible 2D OpenStreetMap fallback active..."` status text when WebGL is disabled, and hid the 2D/3D toggle button when `!webglReady`.

---

## 3. Page-by-Page Screenshot & Visual Audit

Every page consistently rendered `rgb(243, 235, 221)` (`#F3EBDD`) canvas background and `rgb(52, 59, 53)` (`#343B35`) text color across `1440px`, `768px`, `390px`, and `360px`:

- **Landing Page (`/`)** — `landing_{1440px,768px,390px,360px}.png`: Clean editorial spacing, clear `h1` hierarchy, PIP greeting card (`82×82`), animated `LandingNetworkIllustration` SVG, 4 intelligence feature cards, and 3 portal summary cards. Zero overlap on desktop and stacked single-column flow at `360px`.
- **Login Page (`/login`)** — `login_{1440px,768px,390px,360px}.png`: Centered split auth form, password visibility toggle, quick synthetic persona buttons, clear synthetic demo credential disclosure. Zero overflow across viewports.
- **Admin Command Centre (`/admin`)** — `admin_{1440px,768px,390px,360px}.png`: Asymmetric priority layout with PIP alert brief (`88×88`), Leaflet OpenStreetMap topology, stockout risk bar chart, expiry/FEFO counts, active transfers, courier fleet statuses, and audit feed.
- **Truth Engine (`/truth-engine`)** — `truth-engine_{1440px,768px,390px,360px}.png`: PIP banner, active anomaly table (resolve workflow + validation explanation), accessible `?` Toggletip explaining the negative-stock gate, and live transaction submission form.
- **Intelligence (`/intelligence`)** — `intelligence_{1440px,768px,390px,360px}.png`: Tab switcher (`Predictive Stockouts` / `Expiry & FEFO`), horizontal Recharts bar chart of lowest verified runways, assumption/limitation explainer panel (`95%` service-level `Z=1.65`), and risk-ordered prediction table wrapped safely in `.table-wrap`.
- **Redistribution (`/redistribution`)** — `redistribution_{1440px,768px,390px,360px}.png`: Facility/medicine evaluator form, donor candidate table with safety-stock preservation details, 4-strategy counterfactual comparison (`DO_NOTHING`, `REDISTRIBUTE`, `PROCURE`, `HYBRID`), and explicit cost/lead-time assumptions disclaimer. Note: multi-column tables scroll smoothly inside `.table-wrap` on narrow phones without causing document-level overflow.
- **Transfers (`/transfers`)** — `transfers_{1440px,768px,390px,360px}.png`: PIP transfer status card, transfer queue, handover OTP dialog (`<dialog>` modal), and admin courier monitoring table (`IN_TRANSIT`, `DELIVERED_OTP_VERIFIED`).
- **3D Digital Twin (`/network-3d`)** — `digital-twin_{1440px,768px,390px,360px}.png`: React Three Fiber `<Canvas>` rendered studio-warm 3D supply network (`653×458` at `1440px`), interactive node badges (`HUB-CENTRAL-01`, `DH-NORTH-01`, `CHC-WEST-01`, `PHC-EAST-01`, `PHC-SOUTH-01`), Facility Node Inspector side panel, Digital Twin Disruption Simulator form + 5-stage impact summary, toggleable 2D OpenStreetMap, and Accessible 2D Network Status Table.
- **Facility Portal (`/facility`)** — `facility_{1440px,768px,390px,360px}.png`: Confirmed vs withheld unit breakdown (`96 / 996`), PIP facility alert (`68×68`), batch cards & Table View toggle, 21-day consumption trend chart, Shelf Count verification `<dialog>`, and handover OTP access.
- **Courier Dispatch Portal (`/courier`)** — `courier_{1440px,768px,390px,360px}.png`: Mobile-first card layout with large tap buttons, pre-acceptance zone-only privacy notice (`Approx. Corridor: North Zone → East Zone`), step-by-step pickup/transit buttons, and 6-digit OTP completion flow.

---

## 4. Interaction, PIP, Accessibility & Security Verification

- **Session Persistence & RBAC:**
  - Admin reload (`page.reload()`) remained signed in on `/admin`.
  - Facility staff navigating directly to `/admin` were redirected back to `/facility`.
- **Truth Engine Gates:**
  - `Run Truth Scan` updated status banner (`"Scan completed:"`).
  - `Explain Truth Engine Transaction Gate` opened `[role="tooltip"]` and dismissed via `Escape`.
  - Submitting `-9999` consumption triggered backend `422` rejection cleanly rendered as `"Truth Engine Blocked:"`.
- **Redistribution -> Transfer -> Courier Privacy & OTP Delivery E2E:**
  - Requested transfer from `/redistribution` -> approved on `/transfers` -> retrieved 6-digit OTP from `<dialog>`.
  - Signed in as Courier (`Arjun Verma`), verified pickup/destination facility details (`"1. Pickup Location"`) were hidden prior to acceptance, accepted job, confirmed pickup, marked in transit, verified 6-digit OTP delivery, and observed PIP celebratory confirmation (`"Your transfer has been successfully completed"`).
- **PIP Reduced-Motion & Three.js Fallbacks:**
  - Under `prefers-reduced-motion: reduce`, `.pip-float` resolved `animation-duration: 0.01ms` (`1e-05s`).
  - Digital Twin simulation (`WAREHOUSE_DISRUPTION`) updated the 5-stage KPI strip (`"2. Shock Impact"`) and updated PIP's summary (`"Simulation \"Monsoon Demand Surge + Warehouse Stress\" impacted 4 facilities."`).
  - Switching to 2D OpenStreetMap and testing under Chromium `--disable-webgl` both rendered `[aria-label*="Geographic healthcare supply network map"]` cleanly.

---

## 5. Operational Notes / Residual Observations

- **API Rate Limit Under StrictMode QA Sweeps:** Default `api_rate_limit_per_min` in `backend/app/core/config.py` is `300`. During automated multi-viewport Playwright runs under React `StrictMode` (which double-invokes effects in dev), rapid back-to-back navigation exceeded 300 requests/min; the QA `uvicorn` server ran with `MEDGUARD_API_RATE_LIMIT_PER_MIN=2000` so the 40-page sweep completed without synthetic throttling. Normal production single-mount builds stay well below 300 req/min.
- **OpenStreetMap Tiles Offline Fallback:** Leaflet tile requests to external `tile.openstreetmap.org` remain subject to external network reachability, while markers, routes, popups, and the Accessible 2D Network Status Table render independently.
