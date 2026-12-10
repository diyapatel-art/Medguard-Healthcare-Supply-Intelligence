import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useReducedMotion } from 'framer-motion';
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Play, RefreshCw } from 'lucide-react';
import { ApiClientError } from '../api/client';
import { medguardApi } from '../api/medguardApi';
import { AppShell } from '../components/layout/AppShell';
import { PipBanner } from '../components/mascot/PipBanner';
import { SupplyNetwork3D } from '../components/three/SupplyNetwork3D';
import type { RouteFlow3D } from '../components/three/NetworkSceneCanvas';
import { ErrorPanel, LoadingPanel } from '../components/ui/StatePanels';
import { StatusBadge } from '../components/ui/StatusBadge';
import type {
  Facility,
  Medicine,
  NetworkSimulationResponse,
  StockoutPrediction,
  TransferRequestItem,
} from '../types/api';

type ScenarioKind =
  | 'DEMAND_SPIKE'
  | 'SUPPLIER_DELAY'
  | 'WAREHOUSE_DISRUPTION'
  | 'MEDICINE_UNAVAILABLE'
  | 'MULTI_FACILITY_SHORTAGE';

const SCENARIO_DEFAULT_NAMES: Record<ScenarioKind, string> = {
  DEMAND_SPIKE: 'Demand Spike Stress Test',
  SUPPLIER_DELAY: 'Supplier Delivery Delay Stress Test',
  WAREHOUSE_DISRUPTION: 'Regional Hub Disruption Test',
  MEDICINE_UNAVAILABLE: 'Medicine Supply Cutoff Test',
  MULTI_FACILITY_SHORTAGE: 'Multi-Facility Simultaneous Shortage Test',
};

export function NetworkDigitalTwinPage() {
  const prefersReducedMotion = Boolean(useReducedMotion());

  const [facilities, setFacilities] = useState<Facility[]>([]);
  const [medicines, setMedicines] = useState<Medicine[]>([]);
  const [predictions, setPredictions] = useState<StockoutPrediction[]>([]);
  const [transfers, setTransfers] = useState<TransferRequestItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Filters
  const [filterMedId, setFilterMedId] = useState<string>('ALL');
  const [filterRisk, setFilterRisk] = useState<string>('ALL');
  const [highlightCritical, setHighlightCritical] = useState<boolean>(true);
  const [showRedistributionRoutes, setShowRedistributionRoutes] = useState<boolean>(true);
  const [selectedFacilityId, setSelectedFacilityId] = useState<number | null>(null);

  // Digital Twin Simulation controls
  const [simName, setSimName] = useState(SCENARIO_DEFAULT_NAMES.DEMAND_SPIKE);
  const [isCustomSimName, setIsCustomSimName] = useState(false);
  const [scenarioType, setScenarioType] = useState<ScenarioKind>('DEMAND_SPIKE');
  const [demandMultiplier, setDemandMultiplier] = useState('2.5');
  const [delayDays, setDelayDays] = useState('5');
  const [disruptedFacilityId, setDisruptedFacilityId] = useState<string>('');
  const [targetMedId, setTargetMedId] = useState<string>('');
  const [applyInterventions, setApplyInterventions] = useState(true);
  const [runningSim, setRunningSim] = useState(false);
  const [simResult, setSimResult] = useState<NetworkSimulationResponse | null>(null);

  const loadBaseData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [facs, meds, preds, xfers] = await Promise.all([
        medguardApi.listFacilities(),
        medguardApi.listMedicines(),
        medguardApi.listStockoutPredictions(),
        medguardApi.listTransfers(),
      ]);
      setFacilities(facs);
      setMedicines(meds);
      setPredictions(preds);
      setTransfers(xfers);
      if (facs.length > 0 && !selectedFacilityId) setSelectedFacilityId(facs[0].id);
      const hub = facs.find((f) => f.facility_type === 'WAREHOUSE') || facs[0];
      if (hub && !disruptedFacilityId) setDisruptedFacilityId(String(hub.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load supply network state.');
    } finally {
      setLoading(false);
    }
  }, [selectedFacilityId, disruptedFacilityId]);

  useEffect(() => {
    loadBaseData();
  }, [loadBaseData]);

  const filteredPredictions = useMemo(() => {
    return predictions.filter((p) => {
      if (filterMedId !== 'ALL' && String(p.medicine_id) !== filterMedId) return false;
      if (filterRisk !== 'ALL' && p.risk_category !== filterRisk) return false;
      return true;
    });
  }, [predictions, filterMedId, filterRisk]);

  const riskByFacilityId = useMemo(() => {
    const rank: Record<string, number> = {
      DISRUPTED: 5,
      CRITICAL: 4,
      HIGH: 3,
      MODERATE: 2,
      LOW: 1,
      INSUFFICIENT_DATA: 0,
    };
    const map: Record<number, string> = {};

    filteredPredictions.forEach((p) => {
      const curr = map[p.facility_id];
      if (!curr || (rank[p.risk_category] ?? 0) > (rank[curr] ?? 0)) {
        map[p.facility_id] = p.risk_category;
      }
    });

    if (simResult) {
      simResult.affected_pairs.forEach((ap) => {
        if (filterMedId !== 'ALL' && String(ap.medicine_id) !== filterMedId) return;
        const curr = map[ap.facility_id];
        if (!curr || (rank[ap.simulated_risk] ?? 0) > (rank[curr] ?? 0)) {
          map[ap.facility_id] = ap.simulated_risk;
        }
      });
    }

    facilities.forEach((f) => {
      if (!map[f.id]) map[f.id] = 'LOW';
    });
    return map;
  }, [facilities, filteredPredictions, simResult, filterMedId]);

  const highlightedFacilityIds = useMemo(() => {
    const set = new Set<number>();
    if (!highlightCritical) return set;
    Object.entries(riskByFacilityId).forEach(([fid, r]) => {
      if (r === 'CRITICAL' || r === 'HIGH' || r === 'DISRUPTED') {
        set.add(Number(fid));
      }
    });
    return set;
  }, [riskByFacilityId, highlightCritical]);

  const disruptedIdForScene =
    simResult && simResult.scenario_type === 'WAREHOUSE_DISRUPTION'
      ? (simResult.parameters.disrupted_facility_id as number | null | undefined) ?? null
      : null;

  const routes3D = useMemo<RouteFlow3D[]>(() => {
    const list: RouteFlow3D[] = [];

    if (simResult) {
      if (disruptedIdForScene) {
        facilities
          .filter((f) => f.id !== disruptedIdForScene)
          .forEach((f) => {
            list.push({
              id: `disrupt-${disruptedIdForScene}-${f.id}`,
              fromFacilityId: disruptedIdForScene,
              toFacilityId: f.id,
              label: 'Disrupted hub corridor',
              kind: 'DISRUPTED',
            });
          });
      }
      if (showRedistributionRoutes) {
        simResult.proposed_interventions.forEach((iv, idx) => {
          list.push({
            id: `sim-iv-${idx}`,
            fromFacilityId: iv.source_facility_id,
            toFacilityId: iv.destination_facility_id,
            label: `${iv.medicine_name} (${iv.quantity} units)`,
            kind: 'REDISTRIBUTION',
          });
        });
      }
    } else {
      transfers
        .filter((t) => ['APPROVED', 'DISPATCHED', 'PICKED_UP', 'IN_TRANSIT'].includes(t.status))
        .forEach((t) => {
          list.push({
            id: `xfer-${t.id}`,
            fromFacilityId: t.source_facility_id,
            toFacilityId: t.destination_facility_id,
            label: `${t.request_code}: ${t.medicine_name} (${t.quantity_requested})`,
            kind: 'ACTIVE_TRANSFER',
          });
        });

      if (showRedistributionRoutes && list.length === 0) {
        const hub = facilities.find((f) => f.facility_type === 'WAREHOUSE');
        if (hub) {
          facilities
            .filter((f) => f.id !== hub.id)
            .forEach((f) => {
              if (riskByFacilityId[f.id] === 'CRITICAL' || riskByFacilityId[f.id] === 'HIGH') {
                list.push({
                  id: `hub-corridor-${f.id}`,
                  fromFacilityId: hub.id,
                  toFacilityId: f.id,
                  label: `Redistribution corridor to ${f.facility_code}`,
                  kind: 'REDISTRIBUTION',
                });
              }
            });
        }
      }
    }
    return list;
  }, [simResult, disruptedIdForScene, facilities, transfers, showRedistributionRoutes, riskByFacilityId]);

  const [simError, setSimError] = useState<string | null>(null);

  const handleRunSimulation = async (e: React.FormEvent) => {
    e.preventDefault();
    setSimError(null);
    const multNum = Number(demandMultiplier);
    const delayNum = Number(delayDays);
    if (!simName.trim()) {
      setSimError('Enter a scenario name before running the simulation.');
      return;
    }
    if (Number.isNaN(multNum) || multNum < 1 || multNum > 10) {
      setSimError('Demand multiplier must be between 1.0x and 10.0x.');
      return;
    }
    if (Number.isNaN(delayNum) || delayNum < 0 || delayNum > 60) {
      setSimError('Supplier delay must be between 0 and 60 days.');
      return;
    }
    setRunningSim(true);
    try {
      const res = await medguardApi.runNetworkSimulation({
        name: simName.trim(),
        scenario_type: scenarioType,
        demand_multiplier: multNum,
        supplier_delay_days: delayNum,
        disrupted_facility_id:
          scenarioType === 'WAREHOUSE_DISRUPTION' && disruptedFacilityId ? Number(disruptedFacilityId) : undefined,
        target_medicine_id: targetMedId ? Number(targetMedId) : undefined,
        apply_interventions: applyInterventions,
      });
      setSimResult(res);
    } catch (err) {
      setSimError(err instanceof ApiClientError ? err.message : 'Simulation failed.');
    } finally {
      setRunningSim(false);
    }
  };

  const selectedFacility = facilities.find((f) => f.id === selectedFacilityId) || null;
  const selectedFacilityPredictions = predictions.filter((p) => p.facility_id === selectedFacilityId);

  const simComparisonData = simResult
    ? [
        {
          stage: '1. Baseline',
          criticalOrHigh: simResult.baseline_summary.critical_or_high_count,
          shortageUnits: simResult.baseline_summary.total_projected_shortage_units,
        },
        {
          stage: '2. Disruption Impact',
          criticalOrHigh: simResult.simulated_no_intervention_summary.critical_or_high_count,
          shortageUnits: simResult.simulated_no_intervention_summary.total_projected_shortage_units,
        },
        {
          stage: '3. Post-Intervention',
          criticalOrHigh: simResult.simulated_with_intervention_summary.critical_or_high_count,
          shortageUnits: simResult.simulated_with_intervention_summary.total_projected_shortage_units,
        },
      ]
    : [];

  const baselineUnits = simResult?.baseline_summary.total_projected_shortage_units ?? 0;
  const shockUnits = simResult?.simulated_no_intervention_summary.total_projected_shortage_units ?? 0;
  const shockDeltaUnits = shockUnits - baselineUnits;
  const postUnits = simResult?.simulated_with_intervention_summary.total_projected_shortage_units ?? 0;
  const shockRisks = simResult?.simulated_no_intervention_summary.risk_counts || {};
  const totalProposedUnits = simResult
    ? simResult.proposed_interventions.reduce((sum, iv) => sum + iv.quantity, 0)
    : 0;

  return (
    <AppShell title="3D Supply Network & Digital Twin">
      {loading && <LoadingPanel label="Synchronizing 3D supply network and live node statuses..." />}
      {error && <ErrorPanel message={error} onRetry={loadBaseData} />}

      {!loading && !error && (
        <>
          <PipBanner
            mood={simResult ? (simResult.shortages_mitigated_count > 0 ? 'celebrating' : 'alert') : 'guiding'}
            eyebrow="PIP · Digital Twin Guide"
            title={
              simResult
                ? `${simResult.scenario_type.replace(/_/g, ' ')} ("${simResult.name}"): ${shockUnits.toLocaleString()} projected shortage units across ${simResult.affected_facilities_count} facilities.`
                : 'Explore the live supply network or run a disruption scenario below.'
            }
            message={
              simResult
                ? `Shortage volume shifts from ${baselineUnits.toLocaleString()} baseline to ${shockUnits.toLocaleString()} units (${shockRisks.CRITICAL ?? 0} Critical, ${shockRisks.HIGH ?? 0} High, ${shockRisks.MODERATE ?? 0} Moderate) without action; automated transfers stage ${totalProposedUnits.toLocaleString()} units to mitigate ${simResult.shortages_mitigated_count} pair(s).`
                : 'Click any facility node in the 3D topology to inspect its confirmed stocks, or run a stress test to visualize ripple effects.'
            }
            size="sm"
            action={
              <>
                {simResult && (
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => setSimResult(null)}>
                    Clear Simulation
                  </button>
                )}
                <button type="button" className="btn btn-secondary btn-sm" onClick={loadBaseData}>
                  <RefreshCw size={15} aria-hidden="true" />
                  <span>Reset View</span>
                </button>
              </>
            }
          />

          {/* Filters */}
          <div className="card" style={{ display: 'flex', gap: '1.1rem', alignItems: 'flex-end', flexWrap: 'wrap' }}>
            <div className="form-field" style={{ minWidth: '200px' }}>
              <label htmlFor="net-filter-med">Filter by Medicine</label>
              <select id="net-filter-med" className="select" value={filterMedId} onChange={(e) => setFilterMedId(e.target.value)}>
                <option value="ALL">All Essential Medicines</option>
                {medicines.map((m) => (
                  <option key={m.id} value={m.id}>{m.name}</option>
                ))}
              </select>
            </div>

            <div className="form-field" style={{ minWidth: '170px' }}>
              <label htmlFor="net-filter-risk">Filter by Risk</label>
              <select id="net-filter-risk" className="select" value={filterRisk} onChange={(e) => setFilterRisk(e.target.value)}>
                <option value="ALL">All Risk Levels</option>
                <option value="CRITICAL">Critical Only</option>
                <option value="HIGH">High Only</option>
                <option value="MODERATE">Moderate Only</option>
                <option value="LOW">Low Only</option>
              </select>
            </div>

            <div style={{ display: 'flex', gap: '1.15rem', alignItems: 'center', flexWrap: 'wrap', paddingBottom: '0.55rem' }}>
              <label style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', fontSize: '0.9rem', fontWeight: 500 }}>
                <input type="checkbox" checked={highlightCritical} onChange={(e) => setHighlightCritical(e.target.checked)} />
                <span>Highlight Critical Facilities</span>
              </label>
              <label style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', fontSize: '0.9rem', fontWeight: 500 }}>
                <input
                  type="checkbox"
                  checked={showRedistributionRoutes}
                  onChange={(e) => setShowRedistributionRoutes(e.target.checked)}
                />
                <span>Show Supply Route Flows</span>
              </label>
            </div>
          </div>

          {/* 3D Canvas + Facility Inspector */}
          <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1.9fr) minmax(290px, 1fr)', gap: '1.5rem' }} className="network-split">
            <section className="card">
              <SupplyNetwork3D
                facilities={facilities}
                riskByFacilityId={riskByFacilityId}
                routes={routes3D}
                selectedFacilityId={selectedFacilityId}
                onSelectFacility={(fid) => setSelectedFacilityId(fid)}
                highlightedFacilityIds={highlightedFacilityIds}
                disruptedFacilityId={disruptedIdForScene}
                reducedMotion={prefersReducedMotion}
                height="460px"
              />
            </section>

            <aside className="card" aria-label="Selected facility inspector" style={{ display: 'flex', flexDirection: 'column', gap: '0.85rem' }}>
              <h2 style={{ fontSize: '1.1rem' }}>Facility Node Inspector</h2>
              {selectedFacility ? (
                <>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.5rem' }}>
                    <strong>{selectedFacility.name}</strong>
                    <StatusBadge status={riskByFacilityId[selectedFacility.id] || 'LOW'} />
                  </div>
                  <div className="field-hint">
                    {selectedFacility.facility_type} · {selectedFacility.region_zone} ·{' '}
                    {selectedFacility.cold_chain_capable ? 'Cold-Chain Capable' : 'Ambient Only'}
                  </div>

                  <div style={{ borderTop: '1px solid var(--border-subtle)', paddingTop: '0.75rem', display: 'flex', flexDirection: 'column', gap: '0.5rem', maxHeight: '320px', overflowY: 'auto' }}>
                    {selectedFacilityPredictions.map((p) => (
                      <div key={p.medicine_id} className="card-ivory" style={{ padding: '0.65rem 0.85rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                        <div>
                          <div style={{ fontWeight: 600, fontSize: '0.9rem' }}>{p.medicine_name}</div>
                          <div className="field-hint">
                            {p.confirmed_available_quantity} {p.unit} ·{' '}
                            {p.estimated_days_until_stockout !== null ? `${p.estimated_days_until_stockout}d runway` : 'No burn'}
                          </div>
                        </div>
                        <StatusBadge status={p.risk_category} />
                      </div>
                    ))}
                  </div>
                </>
              ) : (
                <p className="field-hint">Click any facility node in the 3D scene or 2D map to inspect its stock.</p>
              )}
            </aside>
          </div>

          {/* Digital Twin Scenario Runner */}
          <section className="card">
            <div className="card-header">
              <div>
                <h2 style={{ fontSize: '1.18rem' }}>Digital Twin Disruption Simulator</h2>
                <p className="field-hint">
                  Test real scenarios against backend stock and consumption data: Baseline → Disruption → Affected Facilities → Intervention → Outcome.
                </p>
              </div>
            </div>

            {simError && (
              <div id="sim-form-error" role="alert" className="field-error" style={{ marginBottom: '0.85rem' }}>
                {simError}
              </div>
            )}

            <form onSubmit={handleRunSimulation} className="grid-3" style={{ alignItems: 'end' }} noValidate>
              <div className="form-field">
                <label htmlFor="sim-name">Scenario Name</label>
                <input
                  id="sim-name"
                  className="input"
                  required
                  aria-invalid={Boolean(simError && !simName.trim())}
                  aria-describedby={simError ? 'sim-form-error' : undefined}
                  value={simName}
                  onChange={(e) => {
                    const val = e.target.value;
                    setSimName(val);
                    setIsCustomSimName(Boolean(val.trim()) && val !== SCENARIO_DEFAULT_NAMES[scenarioType]);
                    if (simError) setSimError(null);
                  }}
                />
              </div>

              <div className="form-field">
                <label htmlFor="sim-type">Disruption Scenario</label>
                <select
                  id="sim-type"
                  className="select"
                  value={scenarioType}
                  onChange={(e) => {
                    const nextType = e.target.value as ScenarioKind;
                    setScenarioType(nextType);
                    if (!isCustomSimName) {
                      setSimName(SCENARIO_DEFAULT_NAMES[nextType]);
                    }
                  }}
                >
                  <option value="DEMAND_SPIKE">Demand Spike</option>
                  <option value="SUPPLIER_DELAY">Supplier Delivery Delay</option>
                  <option value="WAREHOUSE_DISRUPTION">Warehouse Disruption</option>
                  <option value="MEDICINE_UNAVAILABLE">Medicine Unavailability</option>
                  <option value="MULTI_FACILITY_SHORTAGE">Multiple Simultaneous Shortages</option>
                </select>
              </div>

              <div className="form-field">
                <label htmlFor="sim-mult">Demand Multiplier (1x – 10x)</label>
                <input
                  id="sim-mult"
                  type="number"
                  step="0.5"
                  min={1}
                  max={10}
                  className="input"
                  aria-invalid={Boolean(simError)}
                  aria-describedby={simError ? 'sim-form-error' : undefined}
                  value={demandMultiplier}
                  onChange={(e) => {
                    setDemandMultiplier(e.target.value);
                    if (simError) setSimError(null);
                  }}
                />
              </div>

              <div className="form-field">
                <label htmlFor="sim-delay">Supplier Delay (Days)</label>
                <input
                  id="sim-delay"
                  type="number"
                  min={0}
                  max={60}
                  className="input"
                  aria-invalid={Boolean(simError)}
                  aria-describedby={simError ? 'sim-form-error' : undefined}
                  value={delayDays}
                  onChange={(e) => {
                    setDelayDays(e.target.value);
                    if (simError) setSimError(null);
                  }}
                />
              </div>

              {scenarioType === 'WAREHOUSE_DISRUPTION' ? (
                <div className="form-field">
                  <label htmlFor="sim-disrupted-fac">Disrupted Facility / Hub</label>
                  <select id="sim-disrupted-fac" className="select" value={disruptedFacilityId} onChange={(e) => setDisruptedFacilityId(e.target.value)}>
                    {facilities.map((f) => (
                      <option key={f.id} value={f.id}>{f.name}</option>
                    ))}
                  </select>
                </div>
              ) : (
                <div className="form-field">
                  <label htmlFor="sim-med">Target Medicine (optional)</label>
                  <select id="sim-med" className="select" value={targetMedId} onChange={(e) => setTargetMedId(e.target.value)}>
                    <option value="">All Network Medicines</option>
                    {medicines.map((m) => (
                      <option key={m.id} value={m.id}>{m.name}</option>
                    ))}
                  </select>
                </div>
              )}

              <div className="form-field" style={{ justifyContent: 'flex-end' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', marginBottom: '0.4rem', fontSize: '0.88rem' }}>
                  <input type="checkbox" checked={applyInterventions} onChange={(e) => setApplyInterventions(e.target.checked)} />
                  <span>Compute Redistribution Interventions</span>
                </label>
                <button type="submit" className="btn btn-primary" disabled={runningSim}>
                  <Play size={16} aria-hidden="true" />
                  <span>{runningSim ? 'Simulating Twin...' : 'Run Digital Twin Simulation'}</span>
                </button>
              </div>
            </form>

            {simResult && (
              <div style={{ marginTop: '1.75rem', paddingTop: '1.5rem', borderTop: '1px solid var(--border-subtle)', display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
                {/* 5-Stage Summary Strip */}
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(185px, 1fr))', gap: '1rem' }}>
                  <div className="card-ivory" style={{ padding: '1rem' }}>
                    <div className="kpi-label">1. Baseline Shortage</div>
                    <div className="kpi-value">{baselineUnits.toLocaleString()}</div>
                    <div className="field-hint">
                      {simResult.baseline_summary.critical_or_high_count} Crit/High ·{' '}
                      {simResult.baseline_summary.risk_counts.CRITICAL ?? 0} Crit /{' '}
                      {simResult.baseline_summary.risk_counts.HIGH ?? 0} High
                    </div>
                  </div>
                  <div className="card-ivory" style={{ padding: '1rem' }}>
                    <div className="kpi-label">2. Shock Impact (Units)</div>
                    <div className="kpi-value" style={{ color: 'var(--status-critical-fg)' }}>
                      {shockUnits.toLocaleString()}
                    </div>
                    <div className="field-hint">
                      {shockDeltaUnits >= 0 ? `+${shockDeltaUnits.toLocaleString()}` : shockDeltaUnits.toLocaleString()} vs baseline ·{' '}
                      {shockRisks.CRITICAL ?? 0} Crit / {shockRisks.HIGH ?? 0} High / {shockRisks.MODERATE ?? 0} Mod
                    </div>
                  </div>
                  <div className="card-ivory" style={{ padding: '1rem' }}>
                    <div className="kpi-label">3. Affected Facilities</div>
                    <div className="kpi-value">{simResult.affected_facilities_count}</div>
                    <div className="field-hint">{simResult.affected_pairs.length} impacted facility-medicine pairs</div>
                  </div>
                  <div className="card-ivory" style={{ padding: '1rem' }}>
                    <div className="kpi-label">4. Proposed Transfers</div>
                    <div className="kpi-value" style={{ color: 'var(--accent-teal-deep)' }}>
                      {simResult.proposed_interventions.length}
                    </div>
                    <div className="field-hint">{totalProposedUnits.toLocaleString()} total units staged</div>
                  </div>
                  <div className="card-ivory" style={{ padding: '1rem' }}>
                    <div className="kpi-label">5. Post-Intervention Units</div>
                    <div className="kpi-value" style={{ color: 'var(--accent-sage-deep)' }}>
                      {postUnits.toLocaleString()}
                    </div>
                    <div className="field-hint">
                      {simResult.simulated_with_intervention_summary.critical_or_high_count} remaining Crit/High pairs
                    </div>
                  </div>
                </div>

                <div className="grid-2">
                  <div style={{ height: 260 }}>
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={simComparisonData}>
                        <CartesianGrid strokeDasharray="3 3" stroke="rgba(52,59,53,0.1)" />
                        <XAxis dataKey="stage" stroke="#545e56" />
                        <YAxis yAxisId="units" stroke="#3d6d67" allowDecimals={false} />
                        <YAxis yAxisId="pairs" orientation="right" stroke="#b83c34" allowDecimals={false} />
                        <Tooltip contentStyle={{ background: '#ffffff', border: '1px solid rgba(52,59,53,0.18)', borderRadius: 10 }} />
                        <Legend />
                        <Bar yAxisId="units" dataKey="shortageUnits" name="Projected Shortage Units" fill="#76a6a0" radius={[6, 6, 0, 0]} isAnimationActive={false} />
                        <Bar yAxisId="pairs" dataKey="criticalOrHigh" name="Critical / High Risk Pairs" fill="#b83c34" radius={[6, 6, 0, 0]} isAnimationActive={false} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>

                  <div>
                    <h3 style={{ fontSize: '1rem', marginBottom: '0.6rem' }}>
                      Proposed Redistribution Interventions ({simResult.proposed_interventions.length})
                    </h3>
                    {simResult.proposed_interventions.length === 0 ? (
                      <p className="field-hint">No feasible surplus transfers available under this stress scenario.</p>
                    ) : (
                      <div className="table-wrap">
                        <table className="data-table">
                          <thead>
                            <tr>
                              <th scope="col">Route</th>
                              <th scope="col">Medicine</th>
                              <th scope="col">Qty</th>
                              <th scope="col">Action</th>
                            </tr>
                          </thead>
                          <tbody>
                            {simResult.proposed_interventions.map((iv, idx) => (
                              <tr key={idx}>
                                <td>{iv.source_facility_code} → {iv.destination_facility_code}</td>
                                <td>{iv.medicine_name}</td>
                                <td className="mono">{iv.quantity}</td>
                                <td>
                                  <Link
                                    to={`/redistribution?facility_id=${iv.destination_facility_id}&medicine_id=${iv.medicine_id}&qty=${iv.quantity}`}
                                    className="btn btn-secondary btn-sm"
                                  >
                                    Plan
                                  </Link>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                </div>
              </div>
            )}
          </section>

          {/* Accessible 2D Table Alternative */}
          <section className="card">
            <h2 style={{ fontSize: '1.1rem', marginBottom: '0.75rem' }}>Accessible 2D Network Status Table</h2>
            <div className="table-wrap">
              <table className="data-table">
                <caption>Facility-level network status and coordinates (accessible 2D equivalent)</caption>
                <thead>
                  <tr>
                    <th scope="col">Code</th>
                    <th scope="col">Facility</th>
                    <th scope="col">Type</th>
                    <th scope="col">Zone</th>
                    <th scope="col">Cold Chain</th>
                    <th scope="col">Status</th>
                    <th scope="col">Inspect</th>
                  </tr>
                </thead>
                <tbody>
                  {facilities.map((f) => (
                    <tr key={f.id}>
                      <td className="mono">{f.facility_code}</td>
                      <td>{f.name}</td>
                      <td>{f.facility_type}</td>
                      <td>{f.region_zone}</td>
                      <td>{f.cold_chain_capable ? 'Yes' : 'No'}</td>
                      <td><StatusBadge status={riskByFacilityId[f.id] || 'LOW'} /></td>
                      <td>
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => setSelectedFacilityId(f.id)}>
                          Inspect
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </AppShell>
  );
}
