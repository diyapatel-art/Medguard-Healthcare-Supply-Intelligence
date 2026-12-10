import { useCallback, useEffect, useState } from 'react';
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { RefreshCw } from 'lucide-react';
import { medguardApi } from '../api/medguardApi';
import { AppShell } from '../components/layout/AppShell';
import { PipBanner } from '../components/mascot/PipBanner';
import { EmptyPanel, ErrorPanel, LoadingPanel } from '../components/ui/StatePanels';
import { StatusBadge } from '../components/ui/StatusBadge';
import { Toggletip } from '../components/ui/Toggletip';
import type { ExpiryRiskReport, StockoutPrediction } from '../types/api';

export function IntelligencePage() {
  const [tab, setTab] = useState<'stockout' | 'expiry'>('stockout');
  const [predictions, setPredictions] = useState<StockoutPrediction[]>([]);
  const [expiryReports, setExpiryReports] = useState<ExpiryRiskReport[]>([]);
  const [selectedPred, setSelectedPred] = useState<StockoutPrediction | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [preds, exps] = await Promise.all([
        medguardApi.listStockoutPredictions(),
        medguardApi.listExpiryRisks(undefined, 120),
      ]);
      setPredictions(preds);
      setExpiryReports(exps);
      if (preds.length > 0 && !selectedPred) setSelectedPred(preds[0]);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load intelligence predictions.');
    } finally {
      setLoading(false);
    }
  }, [selectedPred]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const runwayChartData = predictions
    .filter((p) => (p.confirmed_stock_runway_days ?? p.days_until_stockout_without_incoming ?? p.estimated_days_until_stockout) !== null)
    .slice(0, 8)
    .map((p) => {
      const confirmed = p.confirmed_stock_runway_days ?? p.days_until_stockout_without_incoming ?? 0;
      const projected = p.projected_runway_days ?? p.estimated_days_until_stockout ?? confirmed;
      return {
        label: `${p.facility_code} · ${p.medicine_code}`,
        confirmedDays: confirmed,
        projectedDays: projected,
        risk: p.risk_category,
      };
    });
  const chartHeight = Math.max(290, runwayChartData.length * 38);

  const riskColor = (r: string) =>
    r === 'CRITICAL' ? '#b83c34' : r === 'HIGH' ? '#c86d51' : r === 'MODERATE' ? '#c48a28' : '#4c6b4e';

  const expiryWarnCount = expiryReports.filter((r) => ['EXPIRED', 'CRITICAL', 'HIGH'].includes(r.expiry_risk_level)).length;

  return (
    <AppShell title="Stockout & Expiry Intelligence">
      <PipBanner
        mood={tab === 'expiry' && expiryWarnCount > 0 ? 'guiding' : 'happy'}
        eyebrow="PIP · Predictive & FEFO Explainer"
        title={
          tab === 'stockout'
            ? 'Transparent statistical stockout runways based on verified stock.'
            : `${expiryWarnCount} batch${expiryWarnCount === 1 ? '' : 'es'} approaching expiry or expired.`
        }
        message={
          tab === 'stockout'
            ? 'Select any row below to inspect its contributing factors, 95% service-level safety buffer, and model limitations.'
            : 'FEFO (First Expiry, First Out) prioritizes batches with the earliest valid expiry dates and verifies whether another clinic can consume excess before expiry.'
        }
        size="sm"
        action={
          <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
            <div role="tablist" aria-label="Intelligence modules" style={{ display: 'flex', gap: '0.45rem', flexWrap: 'wrap' }}>
              <button
                type="button"
                role="tab"
                aria-selected={tab === 'stockout'}
                className={`btn btn-sm ${tab === 'stockout' ? 'btn-primary' : 'btn-secondary'}`}
                onClick={() => setTab('stockout')}
              >
                Predictive Stockouts ({predictions.length})
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={tab === 'expiry'}
                className={`btn btn-sm ${tab === 'expiry' ? 'btn-primary' : 'btn-secondary'}`}
                onClick={() => setTab('expiry')}
              >
                Expiry &amp; FEFO ({expiryReports.length})
              </button>
            </div>
            <button type="button" className="btn btn-secondary btn-sm" onClick={loadData}>
              <RefreshCw size={15} aria-hidden="true" />
              <span>Recalculate</span>
            </button>
          </div>
        }
      />

      {loading && <LoadingPanel label="Running deterministic forecasting and FEFO analysis..." />}
      {error && <ErrorPanel message={error} onRetry={loadData} />}

      {!loading && !error && tab === 'stockout' && (
        <>
          {predictions.length === 0 ? (
            <EmptyPanel title="No stockout projections" description="No facility-medicine pairs have stock or consumption records." />
          ) : (
            <>
              <div className="grid-2">
                <section className="card">
                  <div className="card-header">
                    <div>
                      <h2 style={{ fontSize: '1.08rem' }}>Confirmed vs Projected Runway (Days)</h2>
                      <p className="field-hint">
                        Excludes unverified/stale stock from CONFIRMED; separates unreceived POs into EXPECTED / AT RISK
                      </p>
                    </div>
                  </div>
                  <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', marginBottom: '0.6rem', fontSize: '0.78rem' }} aria-label="Inventory reliability legend">
                    <StatusBadge status="CONFIRMED" />
                    <span className="field-hint">Physically verified shelf stock</span>
                    <StatusBadge status="EXPECTED" />
                    <span className="field-hint">Scheduled unreceived supply</span>
                    <StatusBadge status="AT_RISK" />
                    <span className="field-hint">Uncertain or disrupted PO</span>
                  </div>
                  <div style={{ height: chartHeight }}>
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={runwayChartData} layout="vertical" margin={{ left: 6, right: 16, top: 8, bottom: 8 }}>
                        <CartesianGrid strokeDasharray="3 3" stroke="rgba(52,59,53,0.1)" />
                        <XAxis type="number" stroke="#545e56" unit="d" tick={{ fontSize: 11 }} />
                        <YAxis
                          type="category"
                          dataKey="label"
                          width={165}
                          interval={0}
                          stroke="#545e56"
                          tick={{ fontSize: 11 }}
                        />
                        <Tooltip contentStyle={{ background: '#ffffff', border: '1px solid rgba(52,59,53,0.18)', borderRadius: 10 }} />
                        <Bar dataKey="confirmedDays" name="Confirmed Runway (Days)" radius={[0, 6, 6, 0]} isAnimationActive={false}>
                          {runwayChartData.map((entry) => (
                            <Cell key={`c-${entry.label}`} fill={riskColor(entry.risk)} />
                          ))}
                        </Bar>
                        <Bar dataKey="projectedDays" name="Projected Runway (Days)" fill="#76a6a0" radius={[0, 6, 6, 0]} isAnimationActive={false} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </section>

                <section className="card-ivory">
                  <h2 style={{ fontSize: '1.08rem', marginBottom: '0.65rem' }}>
                    Prediction Assumptions &amp; Limitations
                    <Toggletip
                      label="Reorder Point formula"
                      text="Reorder Point = ceil(Average Daily Consumption × Supplier Lead Time) + max(Configured Safety Stock, 1.65 × Demand StdDev × sqrt(Lead Time))."
                    />
                  </h2>
                  {selectedPred ? (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem', fontSize: '0.9rem' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                        <strong>{selectedPred.facility_name} — {selectedPred.medicine_name}</strong>
                        <div style={{ display: 'flex', gap: '0.35rem', alignItems: 'center', flexWrap: 'wrap' }}>
                          {selectedPred.incoming_supply_status && selectedPred.incoming_supply_status !== 'NONE' && (
                            <StatusBadge status={selectedPred.incoming_supply_status} />
                          )}
                          <StatusBadge status={selectedPred.risk_category} />
                        </div>
                      </div>
                      <div
                        style={{
                          display: 'grid',
                          gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))',
                          gap: '0.5rem',
                          padding: '0.55rem 0.7rem',
                          background: 'var(--bg-card)',
                          borderRadius: '10px',
                          border: '1px solid rgba(52,59,53,0.1)',
                          fontSize: '0.8rem',
                        }}
                      >
                        <div>
                          <div className="field-hint">CONFIRMED (Physical)</div>
                          <strong className="mono" style={{ color: 'var(--accent-sage-deep)' }}>
                            {selectedPred.confirmed_available_quantity} {selectedPred.unit} (
                            {(selectedPred.confirmed_stock_runway_days ?? selectedPred.days_until_stockout_without_incoming) !== null
                              ? `${selectedPred.confirmed_stock_runway_days ?? selectedPred.days_until_stockout_without_incoming}d`
                              : 'N/A'}
                            )
                          </strong>
                        </div>
                        <div>
                          <div className="field-hint">EXPECTED (Unreceived)</div>
                          <strong className="mono" style={{ color: 'var(--accent-teal-deep)' }}>
                            +{selectedPred.expected_incoming_quantity ?? selectedPred.incoming_stock_quantity} {selectedPred.unit}
                            {selectedPred.expected_arrival_date ? ` (${selectedPred.expected_arrival_date})` : ''}
                          </strong>
                        </div>
                        <div>
                          <div className="field-hint">PROJECTED Position</div>
                          <strong className="mono">
                            {selectedPred.projected_stock_position ??
                              selectedPred.confirmed_available_quantity + selectedPred.incoming_stock_quantity}{' '}
                            {selectedPred.unit} (
                            {(selectedPred.projected_runway_days ?? selectedPred.estimated_days_until_stockout) !== null
                              ? `${selectedPred.projected_runway_days ?? selectedPred.estimated_days_until_stockout}d`
                              : 'N/A'}
                            )
                          </strong>
                        </div>
                      </div>
                      <div className="mono" style={{ color: 'var(--accent-teal-deep)', fontSize: '0.82rem' }}>
                        Reorder Pt: {selectedPred.reorder_point} · Lead Time: {selectedPred.supplier_lead_time_days}d · CV: {selectedPred.demand_cv}
                        {selectedPred.uncertainty_level ? ` · Uncertainty: ${selectedPred.uncertainty_level}` : ''}
                      </div>
                      {selectedPred.incoming_order_disclosures && selectedPred.incoming_order_disclosures.length > 0 && (
                        <div>
                          <strong>Incoming Order Disclosures (Not Physically Confirmed):</strong>
                          <ul style={{ margin: '0.3rem 0 0 1.2rem', color: 'var(--text-secondary)', fontSize: '0.83rem' }}>
                            {selectedPred.incoming_order_disclosures.map((ord) => (
                              <li key={ord.order_code}>
                                <span className="mono">{ord.order_code}</span> ({ord.status}, {ord.reliability_tag}): +
                                {ord.remaining_expected_quantity} units
                                {ord.expected_arrival_date ? ` due ${ord.expected_arrival_date}` : ''} — {ord.note}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {selectedPred.procurement_scenarios && selectedPred.procurement_scenarios.length > 0 && (
                        <div>
                          <strong>Procurement Disruption Scenarios (Exploratory Only):</strong>
                          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: '0.4rem', marginTop: '0.35rem' }}>
                            {selectedPred.procurement_scenarios.map((sc) => (
                              <div key={sc.scenario_key} style={{ padding: '0.45rem 0.55rem', background: 'var(--bg-card)', borderRadius: '8px', border: '1px solid rgba(52,59,53,0.1)', fontSize: '0.78rem' }}>
                                <div style={{ fontWeight: 600 }}>{sc.label}</div>
                                <div className="mono">
                                  Runway: {sc.projected_runway_days !== null ? `${sc.projected_runway_days}d` : 'N/A'} (+{sc.expected_supply_units}u)
                                </div>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                      <div>
                        <strong>Contributing Factors:</strong>
                        <ul style={{ margin: '0.3rem 0 0 1.2rem', color: 'var(--text-secondary)' }}>
                          {selectedPred.contributing_factors.map((f, i) => <li key={i}>{f}</li>)}
                        </ul>
                      </div>
                      <div>
                        <strong>Assumptions:</strong>
                        <ul style={{ margin: '0.3rem 0 0 1.2rem', color: 'var(--text-muted)' }}>
                          {selectedPred.assumptions.map((a, i) => <li key={i}>{a}</li>)}
                        </ul>
                      </div>
                      <div>
                        <strong>Limitations:</strong>
                        <ul style={{ margin: '0.3rem 0 0 1.2rem', color: 'var(--text-muted)' }}>
                          {selectedPred.limitations.map((l, i) => <li key={i}>{l}</li>)}
                        </ul>
                      </div>
                    </div>
                  ) : (
                    <p className="field-hint">Select any row below to inspect its assumptions and limitations.</p>
                  )}
                </section>
              </div>

              <section className="card">
                <div className="table-wrap table-compact">
                  <table className="data-table">
                    <caption>Stockout predictions ordered by risk urgency</caption>
                    <thead>
                      <tr>
                        <th scope="col">Facility</th>
                        <th scope="col">Medicine</th>
                        <th scope="col">Confirmed / Expected</th>
                        <th scope="col">Avg Daily</th>
                        <th scope="col">Safety / Reorder Pt</th>
                        <th scope="col">Confirmed / Projected Runway</th>
                        <th scope="col">Supply Status</th>
                        <th scope="col">Risk</th>
                        <th scope="col">Inspect</th>
                      </tr>
                    </thead>
                    <tbody>
                      {predictions.map((p) => {
                        const confRunway = p.confirmed_stock_runway_days ?? p.days_until_stockout_without_incoming;
                        const projRunway = p.projected_runway_days ?? p.estimated_days_until_stockout;
                        const expIncoming = p.expected_incoming_quantity ?? p.incoming_stock_quantity;
                        const supStatus = p.incoming_supply_status ?? (expIncoming > 0 ? 'EXPECTED' : 'NONE');
                        return (
                          <tr key={`${p.facility_id}-${p.medicine_id}`}>
                            <td>{p.facility_name}</td>
                            <td>{p.medicine_name}</td>
                            <td className="mono">
                              <span style={{ color: 'var(--accent-sage-deep)', fontWeight: 600 }}>
                                {p.confirmed_available_quantity}
                              </span>
                              {expIncoming > 0 ? ` (+${expIncoming} exp)` : ''}
                            </td>
                            <td className="mono">{p.avg_daily_consumption}/d (σ={p.demand_std_dev})</td>
                            <td className="mono">{p.effective_safety_stock} / {p.reorder_point}</td>
                            <td className="mono">
                              <strong>{confRunway !== null ? `${confRunway}d` : 'N/A'}</strong>
                              {expIncoming > 0 ? ` / ${projRunway !== null ? `${projRunway}d` : 'N/A'}` : ''}
                            </td>
                            <td>
                              {supStatus !== 'NONE' ? <StatusBadge status={supStatus} /> : <span className="field-hint">Shelf Only</span>}
                            </td>
                            <td><StatusBadge status={p.risk_category} /></td>
                            <td>
                              <button type="button" className="btn btn-secondary btn-sm" onClick={() => setSelectedPred(p)}>
                                Explain
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </section>
            </>
          )}
        </>
      )}

      {!loading && !error && tab === 'expiry' && (
        <section className="card">
          <div className="table-wrap table-compact">
            <table className="data-table">
              <caption>Batch-level expiry risk, FEFO priority rank, and safe transfer feasibility</caption>
              <thead>
                <tr>
                  <th scope="col">FEFO</th>
                  <th scope="col">Facility &amp; Medicine</th>
                  <th scope="col">Batch &amp; Expiry</th>
                  <th scope="col">Qty</th>
                  <th scope="col">Projected Unused</th>
                  <th scope="col">Risk</th>
                  <th scope="col">Recommendation</th>
                </tr>
              </thead>
              <tbody>
                {expiryReports.map((r) => (
                  <tr key={r.inventory_record_id}>
                    <td className="mono">{r.fefo_priority_rank ? `#${r.fefo_priority_rank}` : '—'}</td>
                    <td>
                      <div style={{ fontWeight: 600 }}>{r.facility_name}</div>
                      <div className="field-hint">{r.medicine_name} ({r.storage_requirement})</div>
                    </td>
                    <td className="mono">
                      <div>{r.batch_number}</div>
                      <div className="field-hint">{r.expiry_date} ({r.days_to_expiry}d)</div>
                    </td>
                    <td className="mono">{r.quantity_on_hand}</td>
                    <td className="mono">
                      {r.projected_unused_units_at_expiry} (INR {r.estimated_wastage_value_inr})
                    </td>
                    <td><StatusBadge status={r.expiry_risk_level} /></td>
                    <td style={{ maxWidth: '340px', fontSize: '0.86rem' }}>{r.recommended_action}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </AppShell>
  );
}
