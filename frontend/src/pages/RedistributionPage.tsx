import React, { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { ArrowRightLeft, Sparkles } from 'lucide-react';
import { ApiClientError } from '../api/client';
import { medguardApi } from '../api/medguardApi';
import { AppShell } from '../components/layout/AppShell';
import { PipBanner } from '../components/mascot/PipBanner';
import { ErrorPanel, LoadingPanel } from '../components/ui/StatePanels';
import { StatusBadge } from '../components/ui/StatusBadge';
import { Toggletip } from '../components/ui/Toggletip';
import { useAuth } from '../context/AuthContext';
import type { CounterfactualResponse, Facility, Medicine, RedistributionPlan } from '../types/api';

export function RedistributionPage() {
  const { user } = useAuth();
  const [searchParams] = useSearchParams();
  const [facilities, setFacilities] = useState<Facility[]>([]);
  const [medicines, setMedicines] = useState<Medicine[]>([]);
  const [facilityId, setFacilityId] = useState<string>('');
  const [medicineId, setMedicineId] = useState<string>('');
  const [requestedQty, setRequestedQty] = useState<string>('');

  const [plan, setPlan] = useState<RedistributionPlan | null>(null);
  const [counterfactual, setCounterfactual] = useState<CounterfactualResponse | null>(null);
  const [loadingInit, setLoadingInit] = useState(true);
  const [evaluating, setEvaluating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [transferMsg, setTransferMsg] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);
  const [submittingTransfer, setSubmittingTransfer] = useState<number | null>(null);

  const loadOptions = useCallback(async () => {
    setLoadingInit(true);
    setError(null);
    try {
      const [facs, meds, preds] = await Promise.all([
        medguardApi.listFacilities(),
        medguardApi.listMedicines(),
        medguardApi.listStockoutPredictions(),
      ]);
      setFacilities(facs);
      setMedicines(meds);

      const paramFacId = Number(searchParams.get('facility_id'));
      const paramMedId = Number(searchParams.get('medicine_id'));
      const paramQty = searchParams.get('qty');

      const matchedFac = paramFacId ? facs.find((f) => f.id === paramFacId) : undefined;
      const matchedMed = paramMedId ? meds.find((m) => m.id === paramMedId) : undefined;

      const urgentActionable =
        preds.find(
          (p) =>
            (p.risk_category === 'CRITICAL' || p.risk_category === 'HIGH') &&
            p.avg_daily_consumption > 0 &&
            (user?.role !== 'FACILITY_STAFF' || p.facility_id === user.facility_id),
        ) ||
        preds.find(
          (p) =>
            (p.risk_category === 'CRITICAL' || p.risk_category === 'HIGH') &&
            (user?.role !== 'FACILITY_STAFF' || p.facility_id === user.facility_id),
        );

      const defaultFac =
        matchedFac ||
        (urgentActionable ? facs.find((f) => f.id === urgentActionable.facility_id) : undefined) ||
        facs.find((f) => f.facility_code === 'PHC-EAST-01') ||
        facs[0];
      const defaultMed =
        matchedMed ||
        (urgentActionable ? meds.find((m) => m.id === urgentActionable.medicine_id) : undefined) ||
        meds.find((m) => m.medicine_code === 'MED-PCM-05') ||
        meds[0];

      if (defaultFac) setFacilityId(String(defaultFac.id));
      if (defaultMed) setMedicineId(String(defaultMed.id));
      if (paramQty && Number(paramQty) > 0) setRequestedQty(String(Number(paramQty)));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load facilities and medicines.');
    } finally {
      setLoadingInit(false);
    }
  }, [searchParams, user?.role, user?.facility_id]);

  useEffect(() => {
    loadOptions();
  }, [loadOptions]);

  const runAnalysis = useCallback(async (fid: number, mid: number, qty?: number) => {
    setEvaluating(true);
    setError(null);
    setTransferMsg(null);
    try {
      const [redistPlan, cf] = await Promise.all([
        medguardApi.getRedistributionPlan(fid, mid, qty),
        medguardApi.runCounterfactual(fid, mid, qty),
      ]);
      setPlan(redistPlan);
      setCounterfactual(cf);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : 'Failed to evaluate redistribution & counterfactuals.');
    } finally {
      setEvaluating(false);
    }
  }, []);

  useEffect(() => {
    if (facilityId && medicineId && !loadingInit) {
      runAnalysis(Number(facilityId), Number(medicineId), requestedQty ? Number(requestedQty) : undefined);
    }
  }, [facilityId, medicineId, loadingInit]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleAnalyzeSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!facilityId || !medicineId) return;
    runAnalysis(Number(facilityId), Number(medicineId), requestedQty ? Number(requestedQty) : undefined);
  };

  const handleRequestTransfer = async (sourceFacilityId: number, qty: number) => {
    if (!plan) return;
    setSubmittingTransfer(sourceFacilityId);
    setTransferMsg(null);
    try {
      const tr = await medguardApi.createTransfer({
        source_facility_id: sourceFacilityId,
        destination_facility_id: plan.receiving_facility_id,
        medicine_id: plan.medicine_id,
        quantity_requested: qty,
        urgency: plan.receiving_risk_category === 'CRITICAL' ? 'CRITICAL' : 'HIGH',
      });
      setTransferMsg({
        kind: 'ok',
        text: `Transfer request ${tr.request_code} created (${tr.quantity_requested} units) and queued for Admin approval.`,
      });
    } catch (err) {
      setTransferMsg({
        kind: 'err',
        text: err instanceof ApiClientError ? err.message : 'Unable to create transfer request.',
      });
    } finally {
      setSubmittingTransfer(null);
    }
  };

  const chartData = (counterfactual?.scenarios || []).map((s) => ({
    strategy: s.strategy,
    shortageDays: s.expected_shortage_days,
    totalCostInr: Number(s.estimated_total_cost_inr.toFixed(0)),
  }));

  return (
    <AppShell title="Smart Redistribution & Counterfactual Simulator">
      {loadingInit && <LoadingPanel label="Loading facilities and medicine catalog..." />}
      {error && <ErrorPanel message={error} onRetry={loadOptions} />}

      {!loadingInit && (
        <form onSubmit={handleAnalyzeSubmit} className="card grid-3" style={{ alignItems: 'end' }}>
          <div className="form-field">
            <label htmlFor="redist-facility">Receiving Facility</label>
            <select
              id="redist-facility"
              className="select"
              value={facilityId}
              disabled={user?.role === 'FACILITY_STAFF'}
              onChange={(e) => setFacilityId(e.target.value)}
            >
              {facilities.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.name} ({f.cold_chain_capable ? 'Cold-Chain' : 'Ambient'})
                </option>
              ))}
            </select>
          </div>

          <div className="form-field">
            <label htmlFor="redist-medicine">Essential Medicine</label>
            <select id="redist-medicine" className="select" value={medicineId} onChange={(e) => setMedicineId(e.target.value)}>
              {medicines.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name} ({m.storage_requirement})
                </option>
              ))}
            </select>
          </div>

          <div style={{ display: 'flex', gap: '0.6rem', alignItems: 'flex-end' }}>
            <div className="form-field" style={{ flex: 1 }}>
              <label htmlFor="redist-qty">Target Quantity (optional)</label>
              <input
                id="redist-qty"
                type="number"
                min={1}
                className="input"
                placeholder="Auto-calculate"
                value={requestedQty}
                onChange={(e) => setRequestedQty(e.target.value)}
              />
            </div>
            <button type="submit" className="btn btn-primary" disabled={evaluating}>
              <Sparkles size={16} aria-hidden="true" />
              <span>{evaluating ? 'Simulating...' : 'Evaluate'}</span>
            </button>
          </div>
        </form>
      )}

      {transferMsg && (
        <div
          role="status"
          aria-live="polite"
          className="card"
          style={{
            borderColor: transferMsg.kind === 'ok' ? 'var(--status-healthy-border)' : 'var(--status-critical-border)',
            background: transferMsg.kind === 'ok' ? 'var(--status-healthy-bg)' : 'var(--status-critical-bg)',
            color: transferMsg.kind === 'ok' ? 'var(--status-healthy-fg)' : 'var(--status-critical-fg)',
          }}
        >
          {transferMsg.text}
        </div>
      )}

      {evaluating && <LoadingPanel label="Evaluating donor safety stocks, shelf life, and counterfactual strategies..." />}

      {!evaluating && plan && (
        <>
          <PipBanner
            mood={plan.transfer_feasible ? 'guiding' : 'alert'}
            eyebrow="PIP · Redistribution Advisor"
            title={
              plan.transfer_feasible
                ? `${plan.recommended_sources.length} safe donor ${plan.recommended_sources.length === 1 ? 'facility' : 'facilities'} identified for ${plan.medicine_name}.`
                : `Redistribution blocked for ${plan.receiving_facility_name}.`
            }
            message={
              plan.blocking_reason ||
              `Every candidate preserves the donor facility's safety stock and lead-time demand before recommending a transfer.`
            }
            size="sm"
          />

          <section className="card">
            <div className="card-header">
              <div>
                <h2 style={{ fontSize: '1.15rem' }}>
                  Smart Redistribution Plan — {plan.receiving_facility_name}
                  <Toggletip
                    label="Protected Reserve"
                    text="Protected Reserve = Donor Safety Stock + ceil(Donor Daily Burn × Supplier Lead Time). MEDGUARD never recommends transfers that drop a donor below this reserve."
                  />
                </h2>
                <p className="field-hint">
                  Target: {plan.target_quantity} {plan.unit || 'units'} of {plan.medicine_name} · Storage: {plan.storage_requirement}
                </p>
              </div>
              <StatusBadge status={plan.transfer_feasible ? 'FEASIBLE' : 'BLOCKED'} />
            </div>

            {plan.blocking_reason && (
              <div
                role="alert"
                style={{
                  padding: '0.85rem 1rem',
                  borderRadius: 'var(--radius-sm)',
                  background: 'var(--status-high-bg)',
                  border: '1px solid var(--status-high-border)',
                  color: 'var(--status-high-fg)',
                  marginBottom: '1rem',
                }}
              >
                {plan.blocking_reason}
              </div>
            )}

            {plan.recommended_sources.length > 0 && (
              <div className="table-wrap" style={{ marginBottom: '1.25rem' }}>
                <table className="data-table">
                  <caption>Ranked eligible donor facilities (safety stock &amp; lead-time demand protected)</caption>
                  <thead>
                    <tr>
                      <th scope="col">Source Facility</th>
                      <th scope="col">FEFO Batch</th>
                      <th scope="col">Safe Transfer Qty</th>
                      <th scope="col">Remaining / Protected</th>
                      <th scope="col">Transit &amp; Cost</th>
                      <th scope="col">Score</th>
                      <th scope="col">Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {plan.recommended_sources.map((src) => (
                      <tr key={src.source_facility_id}>
                        <td>
                          <div style={{ fontWeight: 600 }}>{src.source_facility_name}</div>
                          <div className="field-hint">{src.reason_for_recommendation}</div>
                        </td>
                        <td className="mono">{src.recommended_batch_number} ({src.days_to_expiry}d)</td>
                        <td className="mono">{src.recommended_quantity}</td>
                        <td className="mono">
                          {src.source_remaining_after_transfer} / {src.source_protected_reserve}
                          <div style={{ marginTop: '0.2rem' }}><StatusBadge status={src.risk_to_supplier} /></div>
                        </td>
                        <td className="mono">
                          {src.distance_km} km · {src.estimated_travel_minutes}m · INR {src.estimated_transport_cost_inr}
                        </td>
                        <td className="mono">{src.feasibility_score}/100</td>
                        <td>
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            disabled={submittingTransfer === src.source_facility_id}
                            onClick={() => handleRequestTransfer(src.source_facility_id, src.recommended_quantity)}
                          >
                            <ArrowRightLeft size={14} aria-hidden="true" />
                            <span>{submittingTransfer === src.source_facility_id ? 'Creating...' : 'Request Transfer'}</span>
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {plan.rejected_sources.length > 0 && (
              <div>
                <h3 style={{ fontSize: '0.98rem', marginBottom: '0.6rem', color: 'var(--text-secondary)' }}>
                  Rejected Alternative Sources (Transparent Explanations)
                </h3>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th scope="col">Facility</th>
                        <th scope="col">Confirmed / Excluded</th>
                        <th scope="col">Rejection Reason</th>
                      </tr>
                    </thead>
                    <tbody>
                      {plan.rejected_sources.map((rej) => (
                        <tr key={rej.source_facility_id}>
                          <td>{rej.source_facility_name}</td>
                          <td className="mono">{rej.confirmed_available} / {rej.excluded_unverified_units}</td>
                          <td>{rej.rejection_reason}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </section>
        </>
      )}

      {!evaluating && counterfactual && (
        <section className="card">
          <div className="card-header">
            <div>
              <h2 style={{ fontSize: '1.15rem' }}>Counterfactual Decision Simulator (4-Strategy Comparison)</h2>
              <p className="field-hint">
                Recommended strategy: <strong>{counterfactual.recommended_strategy}</strong> over{' '}
                {counterfactual.evaluation_horizon_days}-day planning horizon
              </p>
            </div>
            <StatusBadge status={counterfactual.recommended_strategy} />
          </div>

          <div className="grid-2" style={{ marginBottom: '1.25rem' }}>
            <div style={{ height: 260 }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(52,59,53,0.1)" />
                  <XAxis dataKey="strategy" stroke="#545e56" tick={{ fontSize: 11 }} />
                  <YAxis yAxisId="days" stroke="#c86d51" allowDecimals={false} />
                  <YAxis yAxisId="cost" orientation="right" stroke="#3d6d67" allowDecimals={false} />
                  <Tooltip contentStyle={{ background: '#ffffff', border: '1px solid rgba(52,59,53,0.18)', borderRadius: 10 }} />
                  <Legend />
                  <Bar yAxisId="days" dataKey="shortageDays" name="Expected Shortage (Days)" fill="#c86d51" radius={[6, 6, 0, 0]} isAnimationActive={false} />
                  <Bar yAxisId="cost" dataKey="totalCostInr" name="Est. Total Cost (INR)" fill="#76a6a0" radius={[6, 6, 0, 0]} isAnimationActive={false} />
                </BarChart>
              </ResponsiveContainer>
            </div>

            <div className="card-ivory" style={{ fontSize: '0.88rem', color: 'var(--text-secondary)', display: 'flex', flexDirection: 'column', gap: '0.55rem' }}>
              <strong>Model Assumptions:</strong>
              <ul style={{ margin: '0 0 0 1.2rem' }}>
                {counterfactual.assumptions.map((a, i) => <li key={i}>{a}</li>)}
              </ul>
              <p style={{ color: 'var(--status-warning-fg)', marginTop: '0.4rem' }}>
                <strong>Disclaimer:</strong> {counterfactual.disclaimer}
              </p>
            </div>
          </div>

          <div className="table-wrap table-compact">
            <table className="data-table">
              <caption>Comparison of expected consequences across decision strategies</caption>
              <thead>
                <tr>
                  <th scope="col">Strategy</th>
                  <th scope="col">Feasible</th>
                  <th scope="col">Shortage</th>
                  <th scope="col">Avail. Qty</th>
                  <th scope="col">ETA</th>
                  <th scope="col">Est. Cost</th>
                  <th scope="col">Expiry / Donor</th>
                  <th scope="col">Outcome Summary</th>
                </tr>
              </thead>
              <tbody>
                {counterfactual.scenarios.map((s) => (
                  <tr key={s.strategy}>
                    <td style={{ fontWeight: 700, whiteSpace: 'nowrap' }}>{s.strategy}</td>
                    <td><StatusBadge status={s.feasible ? 'FEASIBLE' : 'BLOCKED'} /></td>
                    <td className="mono">{s.expected_shortage_days}d</td>
                    <td className="mono">{s.quantity_available_over_horizon}</td>
                    <td className="mono">{s.expected_delivery_time_hours !== null ? `${s.expected_delivery_time_hours}h` : '—'}</td>
                    <td className="mono" style={{ whiteSpace: 'nowrap' }}>INR {s.estimated_total_cost_inr.toLocaleString()}</td>
                    <td>
                      <div>{s.expiry_wastage_risk}</div>
                      <div className="field-hint">Donor: {s.risk_to_supplying_facility}</div>
                    </td>
                    <td style={{ minWidth: '180px', fontSize: '0.83rem' }}>{s.summary}</td>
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
