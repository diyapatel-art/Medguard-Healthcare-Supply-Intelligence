"""Milestone 4.6 Product Experience Remediation regression tests."""

from pathlib import Path
from app.models.inventory import InventoryValidationIssue
from app.services.inventory_service import InventoryDomainError, record_inventory_transaction
from app.services.seed_service import reset_synthetic_network
from app.core.rbac import RoleName
from tests.conftest import login_and_get_headers


REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_SRC = REPO_ROOT / "frontend" / "src"


def test_seed_reset_cleans_qa_contamination_while_preserving_genuine_anomalies(client, db_session):
    """P1 #7: Reproducible seed reset removes injected QA test rows and retains the 3 seeded Truth Engine anomalies."""
    try:
        record_inventory_transaction(
            db_session,
            transaction_ref="QA-NEG-TEST-999",
            facility_id=1,
            medicine_id=1,
            batch_id=1,
            transaction_type="CONSUMPTION",
            quantity_delta=-9999,
            has_supporting_document=False,
            reference_note="Simulated QA contamination",
            actor_user_id=1,
            actor_role=RoleName.ADMIN,
        )
    except InventoryDomainError:
        pass

    issues_before = db_session.query(InventoryValidationIssue).all()
    assert any("QA-NEG-TEST-999" in (i.explanation or "") for i in issues_before)

    summary = reset_synthetic_network(db_session)
    db_session.commit()

    issues_after = db_session.query(InventoryValidationIssue).all()
    issue_types = {i.issue_type for i in issues_after}
    assert not any("QA-NEG-TEST-999" in (i.explanation or "") for i in issues_after)
    assert issue_types == {"UNUSUAL_STOCK_JUMP", "EXPIRY_CONTRADICTION", "STALE_INVENTORY"}
    assert summary["open_truth_issues"] == 3


def test_digital_twin_scenarios_produce_distinct_simulation_metrics(client):
    """P0 #2: Changing Digital Twin scenario updates projected shortage units, risk distribution, and interventions."""
    headers = login_and_get_headers(client, "admin@medguard.demo")

    spike_resp = client.post(
        "/api/v1/simulations/network",
        json={
            "name": "Demand Spike Test",
            "scenario_type": "DEMAND_SPIKE",
            "demand_multiplier": 2.5,
            "supplier_delay_days": 5,
            "apply_interventions": True,
        },
        headers=headers,
    )
    assert spike_resp.status_code == 200
    spike = spike_resp.json()

    delay_resp = client.post(
        "/api/v1/simulations/network",
        json={
            "name": "Supplier Delay Test",
            "scenario_type": "SUPPLIER_DELAY",
            "demand_multiplier": 2.5,
            "supplier_delay_days": 5,
            "apply_interventions": True,
        },
        headers=headers,
    )
    assert delay_resp.status_code == 200
    delay = delay_resp.json()

    spike_units = spike["simulated_no_intervention_summary"]["total_projected_shortage_units"]
    delay_units = delay["simulated_no_intervention_summary"]["total_projected_shortage_units"]
    assert spike_units != delay_units
    assert spike["simulated_no_intervention_summary"]["risk_counts"] != delay["simulated_no_intervention_summary"]["risk_counts"]


def test_redistribution_default_shortage_excludes_quarantine_and_protects_reserve(client):
    """P0 #3: Shortage target excludes Truth-Engine-quarantined stock and preserves donor safety stock."""
    headers = login_and_get_headers(client, "admin@medguard.demo")
    preds = client.get("/api/v1/intelligence/stockout-predictions", headers=headers).json()

    actionable = next(
        p for p in preds if p["risk_category"] in ("CRITICAL", "HIGH") and p["avg_daily_consumption"] > 0
    )
    plan_resp = client.get(
        f"/api/v1/intelligence/redistribution-options?receiving_facility_id={actionable['facility_id']}&medicine_id={actionable['medicine_id']}",
        headers=headers,
    )
    assert plan_resp.status_code == 200
    plan = plan_resp.json()
    assert plan["transfer_feasible"] is True
    assert len(plan["recommended_sources"]) >= 1
    for src in plan["recommended_sources"]:
        assert src["source_remaining_after_transfer"] >= src["source_protected_reserve"]


def test_frontend_remediation_contracts_in_source():
    """Verify P0/P1 UI contracts: no 'AI' ML label, honest 3D fallback gating, scenario metric binding, Insufficient Data chart."""
    app_shell = (FRONTEND_SRC / "components" / "layout" / "AppShell.tsx").read_text(encoding="utf-8")
    assert "Stockout & Expiry AI" not in app_shell
    assert "Stockout & Expiry Intelligence" in app_shell

    supply_3d = (FRONTEND_SRC / "components" / "three" / "SupplyNetwork3D.tsx").read_text(encoding="utf-8")
    assert "canvasFailed" in supply_3d
    assert "isShowing3D = webglReady && !prefer2DMode && !canvasFailed" in supply_3d

    twin_page = (FRONTEND_SRC / "pages" / "NetworkDigitalTwinPage.tsx").read_text(encoding="utf-8")
    assert "SCENARIO_DEFAULT_NAMES" in twin_page
    assert "total_projected_shortage_units" in twin_page
    assert "2. Shock Impact (Units)" in twin_page

    admin_page = (FRONTEND_SRC / "pages" / "AdminCommandCentrePage.tsx").read_text(encoding="utf-8")
    assert "Urgent Alerts" in admin_page
    assert "No Data" in admin_page
    assert "counts.INSUFFICIENT_DATA" in admin_page

    redist_page = (FRONTEND_SRC / "pages" / "RedistributionPage.tsx").read_text(encoding="utf-8")
    assert "useSearchParams" in redist_page
    assert "urgentActionable" in redist_page

    vite_cfg = (REPO_ROOT / "frontend" / "vite.config.ts").read_text(encoding="utf-8")
    assert "strictPort: true" in vite_cfg
    assert "'@react-three/drei'" in vite_cfg

    scene_canvas = (FRONTEND_SRC / "components" / "three" / "NetworkSceneCanvas.tsx").read_text(encoding="utf-8")
    assert "zIndexRange={[10, 1]}" in scene_canvas
    assert "isolation: 'isolate'" in scene_canvas
