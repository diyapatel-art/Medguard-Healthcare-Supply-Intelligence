import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { ArrowRight, Network, RefreshCw, ShieldCheck, Truck } from 'lucide-react';
import { medguardApi } from '../api/medguardApi';
import { AppShell } from '../components/layout/AppShell';
import { PipBanner } from '../components/mascot/PipBanner';
import { NetworkMap2D } from '../components/ui/NetworkMap2D';
import { ErrorPanel, LoadingPanel } from '../components/ui/StatePanels';
import { StatusBadge } from '../components/ui/StatusBadge';
import { Toggletip } from '../components/ui/Toggletip';
import type {
  AuditLogItem,
  DispatchMonitoringResponse,
  ExpiryRiskReport,
  Facility,
  StockoutPrediction,
  TransferRequestItem,
  ValidationIssue,
} from '../types/api';

export function AdminCommandCentrePage() {
  const [facilities, setFacilities] = useState<Facility[]>([]);
  const [predictions, setPredictions] = useState<StockoutPrediction[]>([]);
  const [expiryRisks, setExpiryRisks] = useState<ExpiryRiskReport[]>([]);
  const [issues, setIssues] = useState<ValidationIssue[]>([]);
  const [transfers, setTransfers] = useState<TransferRequestItem[]>([]);
  const [dispatchData, setDispatchData] = useState<DispatchMonitoringResponse | null>(null);
  const [recentEvents, setRecentEvents] = useState<AuditLogItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [facs, preds, exps, iss, xfers, disp, logs] = await Promise.all([
        medguardApi.listFacilities(),
        medguardApi.listStockoutPredictions(),
        medguardApi.listExpiryRisks(),
        medguardApi.listValidationIssues(undefined, 'OPEN'),
        medguardApi.listTransfers(),
        medguardApi.getDispatchMonitoring(),
        medguardApi.listAuditLogs(8),
      ]);
      setFacilities(facs);
      setPredictions(preds);
      setExpiryRisks(exps);
      setIssues(iss);
      setTransfers(xfers);
      setDispatchData(disp);
      setRecentEvents(logs);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load command centre overview.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const criticalAlerts = useMemo(
    () => predictions.filter((p) => p.risk_category === 'CRITICAL' || p.risk_category === 'HIGH'),
    [predictions],
  );
  const criticalOnlyCount = useMemo(
    () => predictions.filter((p) => p.risk_category === 'CRITICAL').length,
    [predictions],
  );
  const highOnlyCount = useMemo(
    () => predictions.filter((p) => p.risk_category === 'HIGH').length,
    [predictions],
  );
  const insufficientDataCount = useMemo(
    () => predictions.filter((p) => p.risk_category === 'INSUFFICIENT_DATA').length,
    [predictions],
  );
  const affectedFacilityCount = useMemo(
    () => new Set(criticalAlerts.map((a) => a.facility_id)).size,
    [criticalAlerts],
  );
  const pendingTransfers = transfers.filter((t) => t.status === 'PENDING_APPROVAL');
  const topActionableAlert = criticalAlerts.find((a) => a.avg_daily_consumption > 0) || criticalAlerts[0] || null;
  const redistributionHref = topActionableAlert
    ? `/redistribution?facility_id=${topActionableAlert.facility_id}&medicine_id=${topActionableAlert.medicine_id}`
    : '/redistribution';
  const expiryAtRisk = expiryRisks.filter(
    (e) => e.expiry_risk_level === 'CRITICAL' || e.expiry_risk_level === 'HIGH' || e.expiry_risk_level === 'EXPIRED',
  );

  const riskChartData = useMemo(() => {
    const counts: Record<string, number> = { CRITICAL: 0, HIGH: 0, MODERATE: 0, LOW: 0, INSUFFICIENT_DATA: 0 };
    predictions.forEach((p) => {
      counts[p.risk_category] = (counts[p.risk_category] || 0) + 1;
    });
    return [
      { category: 'Critical', count: counts.CRITICAL, color: '#b83c34' },
      { category: 'High', count: counts.HIGH, color: '#c86d51' },
      { category: 'Moderate', count: counts.MODERATE, color: '#c48a28' },
      { category: 'Low Risk', count: counts.LOW, color: '#4c6b4e' },
      { category: 'No Data', count: counts.INSUFFICIENT_DATA, color: '#8b8677' },
    ];
  }, [predictions]);

  const riskByFacility = useMemo(() => {
    const rank: Record<string, number> = { CRITICAL: 5, HIGH: 4, MODERATE: 3, INSUFFICIENT_DATA: 2, LOW: 1 };
    const map: Record<number, string> = {};
    predictions.forEach((p) => {
      const current = map[p.facility_id];
      if (!current || rank[p.risk_category] > rank[current]) {
        map[p.facility_id] = p.risk_category;
      }
    });
    return map;
  }, [predictions]);

  const pipTitle =
    affectedFacilityCount > 0
      ? `${affectedFacilityCount} ${affectedFacilityCount === 1 ? 'facility needs' : 'facilities need'} attention today.`
      : 'All monitored facilities are within healthy supply margins.';

  const pipMessage = `${criticalAlerts.length} urgent stockout alerts (${criticalOnlyCount} Critical, ${highOnlyCount} High), ${issues.length} open inventory truth flags, ${expiryAtRisk.length} expiry-risk batches, and ${pendingTransfers.length} transfers awaiting approval.`;

  return (
    <AppShell title="Admin Command Centre">
      {loading && <LoadingPanel label="Synchronizing network supply intelligence..." />}
      {error && <ErrorPanel message={error} onRetry={loadAll} />}

      {!loading && !error && (
        <>
          <PipBanner
            mood={affectedFacilityCount > 0 || issues.length > 0 ? 'alert' : 'celebrating'}
            eyebrow="Network Intelligence Brief"
            title={pipTitle}
            message={pipMessage}
            action={
              <>
                <button type="button" className="btn btn-secondary btn-sm" onClick={loadAll}>
                  <RefreshCw size={15} aria-hidden="true" />
                  <span>Refresh</span>
                </button>
                <Link to="/network-3d" className="btn btn-primary btn-sm">
                  <Network size={15} aria-hidden="true" />
                  <span>Launch 3D Supply Network</span>
                </Link>
              </>
            }
          />

          {/* Priority Asymmetric Hero: Critical Alerts + Network Health / 3D Entry */}
          <div className="grid-priority">
            <section className="card">
              <div className="card-header">
                <div>
                  <h2 style={{ fontSize: '1.18rem' }}>
                    Priority Shortage Alerts
                    <Toggletip
                      label="priority shortage alerts"
                      text="Computed solely from Truth-Engine-verified stock and 30-day consumption baselines. Unverified, stale, and quarantined batches are excluded."
                    />
                  </h2>
                  <p className="field-hint">Facilities with lowest verified runway requiring redistribution or procurement</p>
                </div>
                <Link to={redistributionHref} className="btn btn-primary btn-sm">
                  <span>Open Redistribution Engine</span>
                  <ArrowRight size={14} aria-hidden="true" />
                </Link>
              </div>

              <div className="table-wrap table-compact">
                <table className="data-table">
                  <caption>Critical and high urgency medicine shortages</caption>
                  <thead>
                    <tr>
                      <th scope="col">Facility &amp; Medicine</th>
                      <th scope="col">Confirmed / Excluded</th>
                      <th scope="col">Runway</th>
                      <th scope="col">Risk &amp; Plan</th>
                    </tr>
                  </thead>
                  <tbody>
                    {criticalAlerts.length === 0 ? (
                      <tr>
                        <td colSpan={4} style={{ color: 'var(--text-muted)' }}>
                          No critical or high stockout alerts detected.
                        </td>
                      </tr>
                    ) : (
                      criticalAlerts.slice(0, 6).map((item) => (
                        <tr key={`${item.facility_id}-${item.medicine_id}`}>
                          <td>
                            <div style={{ fontWeight: 600 }}>{item.facility_name}</div>
                            <div className="field-hint">{item.medicine_name} · {item.avg_daily_consumption}/day</div>
                          </td>
                          <td className="mono">
                            {item.confirmed_available_quantity} {item.unit}
                            {item.excluded_unverified_quantity > 0 && (
                              <div className="field-hint">({item.excluded_unverified_quantity} excluded)</div>
                            )}
                          </td>
                          <td className="mono">
                            {item.estimated_days_until_stockout !== null ? `${item.estimated_days_until_stockout}d` : 'N/A'}
                          </td>
                          <td>
                            <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: '0.35rem' }}>
                              <StatusBadge status={item.risk_category} />
                              <Link
                                to={`/redistribution?facility_id=${item.facility_id}&medicine_id=${item.medicine_id}`}
                                className="field-hint"
                                style={{ fontWeight: 600, color: 'var(--accent-teal-deep)', textDecoration: 'underline' }}
                              >
                                Evaluate →
                              </Link>
                            </div>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </section>

            <section className="card-ivory" style={{ display: 'flex', flexDirection: 'column', justifyContent: 'flex-start', alignSelf: 'start', gap: '1.15rem' }}>
              <div>
                <h2 style={{ fontSize: '1.15rem', marginBottom: '0.35rem' }}>Network Health &amp; Governance</h2>
                <p className="field-hint">Operational summary across {facilities.length} synthetic facilities · {predictions.length} monitored pairs</p>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.9rem' }}>
                <div className="card" style={{ padding: '1rem' }}>
                  <div className="kpi-label">Urgent Alerts</div>
                  <div className="kpi-value" style={{ color: 'var(--status-critical-fg)' }}>{criticalAlerts.length}</div>
                  <div className="field-hint">{criticalOnlyCount} Critical · {highOnlyCount} High</div>
                </div>
                <div className="card" style={{ padding: '1rem' }}>
                  <div className="kpi-label">Truth Flags</div>
                  <div className="kpi-value" style={{ color: 'var(--status-high-fg)' }}>{issues.length}</div>
                  <div className="field-hint">Open verification items</div>
                </div>
                <div className="card" style={{ padding: '1rem' }}>
                  <div className="kpi-label">Expiry At-Risk</div>
                  <div className="kpi-value" style={{ color: 'var(--status-warning-fg)' }}>{expiryAtRisk.length}</div>
                  <div className="field-hint">{insufficientDataCount} pairs lack history</div>
                </div>
                <div className="card" style={{ padding: '1rem' }}>
                  <div className="kpi-label">Pending Transfers</div>
                  <div className="kpi-value" style={{ color: 'var(--accent-teal-deep)' }}>{pendingTransfers.length}</div>
                  <div className="field-hint">{transfers.length} total logged</div>
                </div>
              </div>

              <div className="card" style={{ background: 'linear-gradient(135deg, #E5F2F0 0%, #FFFFFF 100%)', borderColor: 'var(--border-strong)' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}>
                  <div>
                    <h3 style={{ fontSize: '1rem', color: 'var(--accent-teal-deep)' }}>3D Supply Network &amp; Digital Twin</h3>
                    <p className="field-hint">Inspect live node flows or stress-test warehouse outages and demand surges.</p>
                  </div>
                  <Link to="/network-3d" className="btn btn-teal btn-sm">
                    <Network size={15} aria-hidden="true" />
                    <span>Open 3D Twin</span>
                  </Link>
                </div>
              </div>
            </section>
          </div>

          {/* Regional Map + Stockout Risk Visualization */}
          <div className="grid-2">
            <section className="card">
              <div className="card-header">
                <div>
                  <h2 style={{ fontSize: '1.12rem' }}>Regional Healthcare Supply Map</h2>
                  <p className="field-hint">Geographic risk overview across warehouse, hospital, and clinic nodes</p>
                </div>
                <Link to="/network-3d" className="btn btn-secondary btn-sm">3D View</Link>
              </div>
              <NetworkMap2D facilities={facilities} riskByFacilityId={riskByFacility} height="290px" />
            </section>

            <section className="card">
              <div className="card-header">
                <div>
                  <h2 style={{ fontSize: '1.12rem' }}>Network Stockout Risk Breakdown</h2>
                  <p className="field-hint">
                    All {predictions.length} facility-medicine pairs (distinguishes Insufficient Data from Low Risk)
                  </p>
                </div>
                <Link to="/intelligence" className="btn btn-secondary btn-sm">Detailed Forecasts</Link>
              </div>
              <div style={{ height: 290 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={riskChartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgba(52,59,53,0.1)" />
                    <XAxis dataKey="category" stroke="#545e56" />
                    <YAxis allowDecimals={false} stroke="#545e56" />
                    <Tooltip
                      contentStyle={{
                        background: '#ffffff',
                        border: '1px solid rgba(52,59,53,0.18)',
                        borderRadius: 10,
                        color: '#343b35',
                      }}
                    />
                    <Bar dataKey="count" radius={[8, 8, 0, 0]} isAnimationActive={false}>
                      {riskChartData.map((entry) => (
                        <Cell key={entry.category} fill={entry.color} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </section>
          </div>

          {/* Expiry Intelligence + Active Transfers & Courier Fleet */}
          <div className="grid-2">
            <section className="card">
              <div className="card-header">
                <div>
                  <h2 style={{ fontSize: '1.1rem' }}>Expiry Intelligence Overview</h2>
                  <p className="field-hint">Batches approaching expiry with FEFO rotation guidance</p>
                </div>
                <Link to="/intelligence" className="btn btn-secondary btn-sm">FEFO Queue</Link>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
                {expiryAtRisk.length === 0 ? (
                  <p className="field-hint">No batches are currently at high expiry wastage risk.</p>
                ) : (
                  expiryAtRisk.slice(0, 4).map((e) => (
                    <div
                      key={e.inventory_record_id}
                      className="card-ivory"
                      style={{ padding: '0.9rem 1.05rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.75rem' }}
                    >
                      <div>
                        <div style={{ fontWeight: 600 }}>{e.medicine_name} · <span className="mono">{e.batch_number}</span></div>
                        <div className="field-hint">
                          {e.facility_name} · {e.days_to_expiry}d left · {e.projected_unused_units_at_expiry} unused units
                        </div>
                      </div>
                      <StatusBadge status={e.expiry_risk_level} />
                    </div>
                  ))
                )}
              </div>
            </section>

            <section className="card">
              <div className="card-header">
                <div>
                  <h2 style={{ fontSize: '1.1rem' }}>Active Transfers &amp; Courier Fleet</h2>
                  <p className="field-hint">
                    {dispatchData?.couriers.length ?? 0} simulated couriers · {pendingTransfers.length} pending / {transfers.length} total requests
                  </p>
                </div>
                <Link to="/transfers" className="btn btn-secondary btn-sm">
                  <Truck size={14} aria-hidden="true" />
                  <span>Manage Dispatch</span>
                </Link>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
                {(dispatchData?.couriers || []).map((c) => (
                  <div
                    key={c.id}
                    className="card-ivory"
                    style={{ padding: '0.85rem 1rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.75rem' }}
                  >
                    <div>
                      <div style={{ fontWeight: 600 }}>{c.full_name}</div>
                      <div className="field-hint">
                        {c.vehicle_type} · {c.max_capacity_units} cap · {c.cold_chain_certified ? 'Cold-Chain' : 'Ambient'} · {c.simulated_zone}
                      </div>
                    </div>
                    <StatusBadge status={c.is_available ? 'AVAILABLE' : 'ON_DELIVERY'} />
                  </div>
                ))}
              </div>
            </section>
          </div>

          {/* Recent Operational Events */}
          <section className="card">
            <div className="card-header">
              <div>
                <h2 style={{ fontSize: '1.1rem' }}>Recent Operational &amp; Security Events</h2>
                <p className="field-hint">Live immutable trail from the backend audit log</p>
              </div>
              <Link to="/audit-logs" className="btn btn-secondary btn-sm">
                <ShieldCheck size={14} aria-hidden="true" />
                <span>Full Audit Log</span>
              </Link>
            </div>
            <div className="table-wrap">
              <table className="data-table">
                <caption>Most recent operational and security audit events</caption>
                <thead>
                  <tr>
                    <th scope="col">Time</th>
                    <th scope="col">Action</th>
                    <th scope="col">Role</th>
                    <th scope="col">Entity</th>
                    <th scope="col">Outcome</th>
                  </tr>
                </thead>
                <tbody>
                  {recentEvents.map((ev) => (
                    <tr key={ev.id}>
                      <td className="mono">{new Date(ev.created_at).toLocaleString()}</td>
                      <td className="mono">{ev.action}</td>
                      <td>{ev.actor_role}</td>
                      <td className="mono">{ev.entity_type} #{ev.entity_id}</td>
                      <td><StatusBadge status={ev.outcome} /></td>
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
