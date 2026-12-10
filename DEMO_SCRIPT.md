# MEDGUARD — 3-Minute Live Hackathon Demo Script

> **Setup before presenting:** Backend (`127.0.0.1:8000`) and Frontend (`http://127.0.0.1:5173`) running against the seeded synthetic PostgreSQL (`medguard_verify`) or SQLite database. Open `http://127.0.0.1:5173`. Demo password for all accounts: `MedGuard#Demo2026`.

---

## 0:00 – 0:25 | Landing & Sign-In (`/` -> `/login` -> `/admin`)

- **Action:** Briefly show the landing overview, click **Sign in to Workspace**, select **Command Admin** (`admin@medguard.demo`), and submit.
- **Narration:** *"MEDGUARD is a healthcare supply-resilience intelligence platform—one responsive web app serving three role-isolated interfaces: Command Admin, Facility Staff, and Mobile Couriers. Every figure shown here is synthetic demonstration data."*
- **Highlight on `/admin`:** PIP's live banner summarizing active alerts from PostgreSQL, KPI hierarchy, and immediate triage cards.

---

## 0:25 – 0:55 | 1. Inventory Anomaly Detection (`/truth-engine`)

- **Action:** Click **Truth Engine** in the sidebar. Point out the 3 seeded real anomalies:
  1. `PHC-EAST-01` **Paracetamol 500mg (`UNUSUAL_STOCK_JUMP`)**: `+880` undocumented adjustment (`20 -> 900`) automatically **QUARANTINED** (`0` transferable; only `ADMIN` can clear).
  2. `CHC-WEST-01` **Salbutamol (`EXPIRY_CONTRADICTION`)**: `B-SAL-BAD` where expiry precedes manufacturing date (**INVALID**).
  3. `PHC-SOUTH-01` **Metformin (`STALE_INVENTORY`)**: `38` days since physical count.
- **Narration:** *"Most dashboards forecast straight from dirty stock counts. MEDGUARD's Inventory Truth Engine gates every batch first so quarantined, stale, and invalid batches never enter usable stock."*

---

## 0:55 – 1:25 | 2. Stockout & Expiry Intelligence (`/intelligence`)

- **Action:** Click **Intelligence**. Filter or highlight `PHC-EAST-01` **Amoxicillin** and point out the visual separation between **`CONFIRMED`** (verified shelf units), **`EXPECTED`** (pending inbound transit), and **`AT RISK`** (unverified/disrupted POs), plus **Expiry & FEFO** risk batches.
- **Narration:** *"MEDGUARD separates physically verified runway from expected procurement. Unreceived purchase orders cannot mask an empty clinic shelf today, and FEFO identifies near-expiry batches before they waste."*

---

## 1:25 – 2:00 | 3 & 4. Smart Redistribution & Counterfactual Simulator (`/redistribution`)

- **Action:** Click **Redistribution**. Select receiver **`PHC-EAST-01`** and **`Amoxicillin 500mg`**.
  - Show ranked candidate sources (`DH-NORTH-01` / `PHC-SOUTH-01`) vs rejected sources, noting donor **safety stock + lead-time demand protection** and **FEFO batch selection**.
  - Scroll to the **Counterfactual Decision Simulator** comparing **`DO_NOTHING`**, **`REDISTRIBUTE`**, **`PROCURE`**, and **`HYBRID`** over a 14-day horizon (shortage days avoided vs transport/procurement/handling cost and assumption sensitivity).
- **Narration:** *"Before moving stock, MEDGUARD proves the donor clinic won't suffer its own stockout, checks cold-chain & shelf-life constraints, and quantifies whether redistributing beats buying new stock or doing nothing."*

---

## 2:00 – 2:30 | 5. 3D Supply Network & Digital Twin (`/network-3d`)

- **Action:** Click **3D Network**. Click a facility node to inspect stock in the right panel, briefly toggle **`Switch to 2D Accessible Map`** (accessibility fallback), then scroll to **Digital Twin Disruption Simulator**, choose **`Demand Spike`** (`2.5x`) and click **`Run Digital Twin Simulation`**.
- **Narration:** *"Our interactive Three.js Digital Twin runs live against backend database records: Baseline -> Shock Impact -> Affected Facilities -> Automated Redistribution Interventions -> Post-Intervention Outcome."*

---

## 2:30 – 3:00 | 6. Privacy-Scoped Courier Dispatch & OTP Handover (`/transfers` -> `/courier` -> `/facility`)

- **Action:**
  1. On `/transfers`, click **`Approve`** on a pending transfer (locks source inventory atomically and generates a courier offer).
  2. Click **`Sign out`** (fires server-side `/api/v1/auth/logout` JWT revocation), switch viewport or keep desktop, sign in as **`Courier (Cold-Chain)`** (`courier.arjun@medguard.demo`): show **zone-only** offer preview before acceptance (zero hospital inventory exposed), click **`Accept Offer`**, then **`Mark Picked Up`** -> **`In Transit`**.
  3. Sign in as **`Eastside PHC Staff`** (`staff.phceast@medguard.demo`) on `/facility`, open **`OTP`** for the inbound transfer, and confirm handover—settling inventory atomically at both clinics.
- **Closing Line:** *"See the failure. Simulate the consequences. Prevent the shortage."*
