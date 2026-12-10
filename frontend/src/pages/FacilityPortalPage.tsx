import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { CheckSquare, KeyRound, MapPin, RefreshCw, Snowflake } from 'lucide-react';
import { ApiClientError } from '../api/client';
import { medguardApi } from '../api/medguardApi';
import { MedicineCategoryIllustration } from '../components/illustrations/MedicalIcons';
import { AppShell } from '../components/layout/AppShell';
import { PipBanner } from '../components/mascot/PipBanner';
import { ModalDialog } from '../components/ui/ModalDialog';
import { EmptyPanel, ErrorPanel, LoadingPanel } from '../components/ui/StatePanels';
import { StatusBadge } from '../components/ui/StatusBadge';
import { Toggletip } from '../components/ui/Toggletip';
import { useAuth } from '../context/AuthContext';
import type {
  ConsumptionPoint,
  ExpiryRiskReport,
  Facility,
  InventoryRecord,
  StockoutPrediction,
  TransferRequestItem,
  ValidationIssue,
} from '../types/api';

export function FacilityPortalPage() {
  const { user } = useAuth();
  const [facility, setFacility] = useState<Facility | null>(null);
  const [inventory, setInventory] = useState<InventoryRecord[]>([]);
  const [consumption, setConsumption] = useState<ConsumptionPoint[]>([]);
  const [predictions, setPredictions] = useState<StockoutPrediction[]>([]);
  const [expiryRisks, setExpiryRisks] = useState<ExpiryRiskReport[]>([]);
  const [issues, setIssues] = useState<ValidationIssue[]>([]);
  const [transfers, setTransfers] = useState<TransferRequestItem[]>([]);
  const [selectedMedId, setSelectedMedId] = useState<string>('');
  const [viewMode, setViewMode] = useState<'cards' | 'table'>('cards');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  // Verification modal
  const [verifyTarget, setVerifyTarget] = useState<InventoryRecord | null>(null);
  const [verifyQty, setVerifyQty] = useState('');
  const [verifyNotes, setVerifyNotes] = useState('');
  const [verifyErr, setVerifyErr] = useState<string | null>(null);
  const [verifying, setVerifying] = useState(false);

  // OTP Modal
  const [otpModal, setOtpModal] = useState<{ transferId: number; jobCode: string; otp: string; status: string } | null>(null);

  const loadFacilityData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [facs, inv, cons, preds, exps, iss, xfers] = await Promise.all([
        medguardApi.listFacilities(),
        medguardApi.listInventory(),
        medguardApi.listConsumptionHistory(),
        medguardApi.listStockoutPredictions(),
        medguardApi.listExpiryRisks(undefined, 90),
        medguardApi.listValidationIssues(undefined, 'OPEN'),
        medguardApi.listTransfers(),
      ]);
      setFacility(facs[0] || null);
      setInventory(inv);
      setConsumption(cons);
      setPredictions(preds);
      setExpiryRisks(exps);
      setIssues(iss);
      setTransfers(xfers);

      if (inv.length > 0) {
        setSelectedMedId((prev) => prev || String(inv[0].medicine_id));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load facility workspace.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadFacilityData();
  }, [loadFacilityData]);

  const medicinesInFacility = useMemo(() => {
    const map = new Map<number, string>();
    inventory.forEach((r) => map.set(r.medicine_id, r.medicine_name));
    return Array.from(map.entries());
  }, [inventory]);

  const chartSeries = useMemo(() => {
    if (!selectedMedId) return [];
    return consumption
      .filter((c) => String(c.medicine_id) === selectedMedId)
      .slice(-21)
      .map((c) => ({ date: c.usage_date.slice(5), consumed: c.quantity_consumed }));
  }, [consumption, selectedMedId]);

  const totalConfirmed = inventory.reduce((s, r) => s + r.confirmed_transferable_quantity, 0);
  const totalReported = inventory.reduce((s, r) => s + r.quantity_on_hand, 0);
  const criticalCount = predictions.filter((p) => p.risk_category === 'CRITICAL' || p.risk_category === 'HIGH').length;
  const expiryWarnCount = expiryRisks.filter((e) => e.expiry_risk_level !== 'LOW').length;

  const handleVerifySubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!verifyTarget) return;
    setVerifyErr(null);
    setVerifying(true);
    try {
      await medguardApi.verifyInventoryRecord(verifyTarget.id, Number(verifyQty), verifyNotes.trim() || undefined);
      setFeedback(`Physical verification saved for ${verifyTarget.medicine_name} (Batch ${verifyTarget.batch_number}).`);
      setVerifyTarget(null);
      await loadFacilityData();
    } catch (err) {
      setVerifyErr(err instanceof ApiClientError ? err.message : 'Verification failed.');
    } finally {
      setVerifying(false);
    }
  };

  const handleViewOtp = async (transferId: number) => {
    try {
      const res = await medguardApi.getHandoverOtp(transferId);
      setOtpModal({ transferId, jobCode: res.job_code, otp: res.handover_otp, status: res.status });
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : 'Unable to retrieve handover OTP.');
    }
  };

  const pipMood = criticalCount > 0 || issues.length > 0 ? 'alert' : expiryWarnCount > 0 ? 'guiding' : 'celebrating';
  const pipTitle =
    criticalCount > 0
      ? `${criticalCount} medicine ${criticalCount === 1 ? 'stock is' : 'stocks are'} running critically low.`
      : issues.length > 0
        ? `${issues.length} inventory ${issues.length === 1 ? 'record needs' : 'records need'} physical verification.`
        : 'All facility batches are verified and well-stocked.';

  return (
    <AppShell title={user?.facility_name ? user.facility_name : 'Healthcare Facility Portal'}>
      {loading && <LoadingPanel label="Loading facility batches, consumption trends, and transfer pipeline..." />}
      {error && <ErrorPanel message={error} onRetry={loadFacilityData} />}

      {feedback && (
        <div role="status" aria-live="polite" className="card" style={{ borderColor: 'var(--status-healthy-border)', background: 'var(--status-healthy-bg)', color: 'var(--status-healthy-fg)' }}>
          {feedback}
        </div>
      )}

      {!loading && !error && (
        <>
          {/* Facility Identity Strip */}
          {facility && (
            <section className="card-ivory" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '1rem' }}>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.25rem' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.55rem', flexWrap: 'wrap' }}>
                  <span className="badge badge-info">{facility.facility_type}</span>
                  <span className="mono field-hint">{facility.facility_code}</span>
                  <span className="badge badge-low">
                    <Snowflake size={12} aria-hidden="true" />
                    <span>{facility.cold_chain_capable ? 'Cold-Chain Equipped' : 'Ambient Storage'}</span>
                  </span>
                </div>
                <div style={{ fontSize: '0.94rem', color: 'var(--text-secondary)', display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                  <MapPin size={15} aria-hidden="true" />
                  <span>{facility.address_summary} · {facility.region_zone}</span>
                </div>
              </div>

              <div style={{ display: 'flex', gap: '1.5rem', alignItems: 'center', flexWrap: 'wrap' }}>
                <div>
                  <div className="kpi-label">Confirmed Usable</div>
                  <div className="kpi-value" style={{ fontSize: '1.65rem', color: 'var(--accent-sage-deep)' }}>
                    {totalConfirmed} <span style={{ fontSize: '0.88rem', color: 'var(--text-muted)', fontWeight: 500 }}>/ {totalReported}</span>
                  </div>
                </div>
                <button type="button" className="btn btn-secondary btn-sm" onClick={loadFacilityData}>
                  <RefreshCw size={15} aria-hidden="true" />
                  <span>Refresh</span>
                </button>
                <Link to="/redistribution" className="btn btn-primary btn-sm">Request Emergency Stock</Link>
              </div>
            </section>
          )}

          <PipBanner
            mood={pipMood}
            eyebrow="PIP · Facility Assistant"
            title={pipTitle}
            message={`Confirmed usable stock: ${totalConfirmed} units (${Math.max(0, totalReported - totalConfirmed)} units withheld by Truth Engine). ${expiryWarnCount} batches flagged in Expiry Intelligence.`}
            action={
              issues.length > 0 ? (
                <Link to="/truth-engine" className="btn btn-secondary btn-sm">Inspect Truth Flags ({issues.length})</Link>
              ) : undefined
            }
            size="sm"
          />

          {/* Medicine Batch Cards / Table */}
          <section style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem' }}>
              <div>
                <h2 style={{ fontSize: '1.2rem' }}>
                  Medicine Batches &amp; Physical Verification
                  <Toggletip
                    label="verification status"
                    text="Only VERIFIED, valid, unexpired batches count toward Confirmed Transferable stock. Stale (>30 days) or quarantined batches require physical count verification."
                  />
                </h2>
                <p className="field-hint">Inspect expiry dates, verification health, and submit shelf counts</p>
              </div>
              <div style={{ display: 'flex', gap: '0.45rem' }}>
                <button
                  type="button"
                  className={`btn btn-sm ${viewMode === 'cards' ? 'btn-primary' : 'btn-secondary'}`}
                  onClick={() => setViewMode('cards')}
                >
                  Batch Cards
                </button>
                <button
                  type="button"
                  className={`btn btn-sm ${viewMode === 'table' ? 'btn-primary' : 'btn-secondary'}`}
                  onClick={() => setViewMode('table')}
                >
                  Table View
                </button>
              </div>
            </div>

            {inventory.length === 0 ? (
              <EmptyPanel title="No inventory batches recorded" description="Use the Truth Engine transaction gate to log incoming medicine receipts." />
            ) : viewMode === 'cards' ? (
              <div className="grid-batches">
                {inventory.map((rec) => {
                  const daysToExp = Math.ceil((new Date(rec.expiry_date).getTime() - Date.now()) / (1000 * 60 * 60 * 24));
                  const ratio = rec.safety_stock_level > 0 ? Math.min(100, Math.round((rec.confirmed_transferable_quantity / (rec.safety_stock_level * 2)) * 100)) : 100;

                  return (
                    <article key={rec.id} className="card card-interactive" style={{ display: 'flex', flexDirection: 'column', gap: '0.9rem' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '0.75rem' }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
                          <MedicineCategoryIllustration storageRequirement={rec.storage_requirement} dosageForm={rec.medicine_name} size={46} />
                          <div>
                            <h3 style={{ fontSize: '1rem' }}>{rec.medicine_name}</h3>
                            <div className="mono field-hint">Batch {rec.batch_number}</div>
                          </div>
                        </div>
                        <StatusBadge status={rec.verification_status} />
                      </div>

                      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.5rem', background: 'var(--bg-surface)', padding: '0.75rem', borderRadius: 'var(--radius-sm)' }}>
                        <div>
                          <div className="field-hint">Confirmed Usable</div>
                          <div className="mono" style={{ fontSize: '1.15rem', fontWeight: 700, color: 'var(--accent-sage-deep)' }}>
                            {rec.confirmed_transferable_quantity}
                          </div>
                        </div>
                        <div>
                          <div className="field-hint">Reported / Safety</div>
                          <div className="mono" style={{ fontSize: '0.95rem', fontWeight: 600 }}>
                            {rec.quantity_on_hand} / {rec.safety_stock_level}
                          </div>
                        </div>
                      </div>

                      <div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: '0.3rem' }}>
                          <span>Exp: {rec.expiry_date} ({daysToExp}d)</span>
                          <span>{rec.storage_requirement}</span>
                        </div>
                        <div style={{ height: '7px', borderRadius: '999px', background: 'var(--bg-muted)', overflow: 'hidden' }}>
                          <div
                            style={{
                              width: `${ratio}%`,
                              height: '100%',
                              background: rec.confirmed_transferable_quantity < rec.safety_stock_level ? '#c86d51' : '#829c83',
                            }}
                          />
                        </div>
                      </div>

                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        style={{ marginTop: 'auto' }}
                        onClick={() => {
                          setVerifyTarget(rec);
                          setVerifyQty(String(rec.quantity_on_hand));
                          setVerifyNotes('');
                          setVerifyErr(null);
                        }}
                      >
                        <CheckSquare size={15} aria-hidden="true" />
                        <span>Verify Shelf Count</span>
                      </button>
                    </article>
                  );
                })}
              </div>
            ) : (
              <div className="card">
                <div className="table-wrap">
                  <table className="data-table">
                    <caption>Facility batch inventory records</caption>
                    <thead>
                      <tr>
                        <th scope="col">Medicine</th>
                        <th scope="col">Batch &amp; Dates</th>
                        <th scope="col">On Hand / Reserved</th>
                        <th scope="col">Confirmed Usable</th>
                        <th scope="col">Truth Status</th>
                        <th scope="col">Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {inventory.map((rec) => (
                        <tr key={rec.id}>
                          <td>
                            <div style={{ fontWeight: 600 }}>{rec.medicine_name}</div>
                            <div className="field-hint">{rec.storage_requirement}</div>
                          </td>
                          <td className="mono">
                            <div>{rec.batch_number}</div>
                            <div className="field-hint">Exp {rec.expiry_date}</div>
                          </td>
                          <td className="mono">{rec.quantity_on_hand} / {rec.reserved_quantity} res</td>
                          <td className="mono" style={{ fontWeight: 700, color: 'var(--accent-sage-deep)' }}>{rec.confirmed_transferable_quantity}</td>
                          <td><StatusBadge status={rec.verification_status} /></td>
                          <td>
                            <button
                              type="button"
                              className="btn btn-secondary btn-sm"
                              onClick={() => {
                                setVerifyTarget(rec);
                                setVerifyQty(String(rec.quantity_on_hand));
                                setVerifyNotes('');
                                setVerifyErr(null);
                              }}
                            >
                              Verify Count
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </section>

          {/* Consumption Chart + Forecasts & Transfers */}
          <div className="grid-2">
            <section className="card">
              <div className="card-header">
                <div>
                  <h2 style={{ fontSize: '1.1rem' }}>Consumption Trend (Last 21 Days)</h2>
                  <p className="field-hint">Synthetic dispensing history driving reorder points</p>
                </div>
                <label htmlFor="facility-med-chart" className="visually-hidden">Select medicine for consumption chart</label>
                <select
                  id="facility-med-chart"
                  className="select"
                  style={{ width: 'auto' }}
                  value={selectedMedId}
                  onChange={(e) => setSelectedMedId(e.target.value)}
                >
                  {medicinesInFacility.map(([id, name]) => (
                    <option key={id} value={id}>{name}</option>
                  ))}
                </select>
              </div>
              <div style={{ height: 250 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={chartSeries}>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgba(52,59,53,0.1)" />
                    <XAxis dataKey="date" stroke="#545e56" tick={{ fontSize: 11 }} />
                    <YAxis stroke="#545e56" />
                    <Tooltip contentStyle={{ background: '#ffffff', border: '1px solid rgba(52,59,53,0.18)', borderRadius: 10 }} />
                    <Area type="monotone" dataKey="consumed" stroke="#4c6b4e" fill="rgba(130, 156, 131, 0.28)" strokeWidth={2.2} />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            </section>

            <section className="card">
              <div className="card-header">
                <div>
                  <h2 style={{ fontSize: '1.1rem' }}>Stockout Forecasts &amp; Active Transfers</h2>
                  <p className="field-hint">Quick runway and handover OTP access</p>
                </div>
                <Link to="/transfers" className="btn btn-secondary btn-sm">All Transfers</Link>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.7rem' }}>
                {predictions.slice(0, 3).map((p) => {
                  const confRunway = p.confirmed_stock_runway_days ?? p.days_until_stockout_without_incoming;
                  const projRunway = p.projected_runway_days ?? p.estimated_days_until_stockout;
                  const expIncoming = p.expected_incoming_quantity ?? p.incoming_stock_quantity;
                  const supplyStatus = p.incoming_supply_status ?? (expIncoming > 0 ? 'EXPECTED' : 'NONE');
                  return (
                    <div key={`${p.facility_id}-${p.medicine_id}`} className="card-ivory" style={{ padding: '0.8rem 1rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.6rem', flexWrap: 'wrap' }}>
                      <div>
                        <div style={{ fontWeight: 600 }}>{p.medicine_name}</div>
                        <div className="field-hint">
                          <strong style={{ color: 'var(--accent-sage-deep)' }}>CONFIRMED:</strong>{' '}
                          {p.confirmed_available_quantity} {p.unit} ({confRunway !== null ? `${confRunway}d` : 'N/A'})
                          {expIncoming > 0 && (
                            <>
                              {' · '}
                              <strong>EXPECTED:</strong> +{expIncoming} (Projected: {projRunway !== null ? `${projRunway}d` : 'N/A'})
                            </>
                          )}
                        </div>
                      </div>
                      <div style={{ display: 'flex', gap: '0.35rem', alignItems: 'center', flexWrap: 'wrap' }}>
                        {supplyStatus !== 'NONE' && <StatusBadge status={supplyStatus} />}
                        <StatusBadge status={p.risk_category} />
                      </div>
                    </div>
                  );
                })}
                {transfers.slice(0, 2).map((tr) => (
                  <div key={tr.id} className="card-ivory" style={{ padding: '0.8rem 1rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                    <div>
                      <div className="mono" style={{ fontWeight: 700 }}>{tr.request_code} · {tr.medicine_name} ({tr.quantity_requested})</div>
                      <div className="field-hint">{tr.source_facility_name} → {tr.destination_facility_name}</div>
                    </div>
                    <div style={{ display: 'flex', gap: '0.45rem', alignItems: 'center' }}>
                      <StatusBadge status={tr.status} />
                      {user?.facility_id === tr.destination_facility_id &&
                        tr.delivery_job_id !== null &&
                        !['CANCELLED', 'REJECTED', 'COMPLETED'].includes(tr.status) && (
                          <button type="button" className="btn btn-teal btn-sm" onClick={() => handleViewOtp(tr.id)}>
                            <KeyRound size={14} aria-hidden="true" />
                            <span>OTP</span>
                          </button>
                        )}
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </div>
        </>
      )}

      {/* Verify Modal */}
      <ModalDialog
        open={Boolean(verifyTarget)}
        onClose={() => setVerifyTarget(null)}
        title={verifyTarget ? `Verify ${verifyTarget.medicine_name}` : 'Verify Inventory'}
      >
        {verifyTarget && (
          <form onSubmit={handleVerifySubmit} className="form-grid">
            <p className="field-hint">
              Batch <strong className="mono">{verifyTarget.batch_number}</strong> · Current system count:{' '}
              <strong>{verifyTarget.quantity_on_hand}</strong>
            </p>
            {verifyErr && <div id="verify-count-err" role="alert" className="field-error">{verifyErr}</div>}
            <div className="form-field">
              <label htmlFor="verify-count">Physical Shelf Count</label>
              <input
                id="verify-count"
                type="number"
                min={0}
                required
                aria-invalid={Boolean(verifyErr)}
                aria-describedby={verifyErr ? 'verify-count-err' : undefined}
                className="input"
                value={verifyQty}
                onChange={(e) => setVerifyQty(e.target.value)}
              />
            </div>
            <div className="form-field">
              <label htmlFor="verify-notes">Verification Notes</label>
              <input
                id="verify-notes"
                className="input"
                placeholder="e.g., Physical carton count verified on shelf"
                value={verifyNotes}
                onChange={(e) => setVerifyNotes(e.target.value)}
              />
            </div>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.6rem' }}>
              <button type="button" className="btn btn-secondary" onClick={() => setVerifyTarget(null)}>Cancel</button>
              <button type="submit" className="btn btn-primary" disabled={verifying}>
                {verifying ? 'Saving...' : 'Submit Verification'}
              </button>
            </div>
          </form>
        )}
      </ModalDialog>

      {/* Handover OTP Modal */}
      <ModalDialog
        open={Boolean(otpModal)}
        onClose={() => setOtpModal(null)}
        title="Receiving Handover OTP"
      >
        {otpModal && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
            <p className="field-hint">
              Provide this 6-digit OTP to the assigned courier upon physical delivery for job <strong className="mono">{otpModal.jobCode}</strong>.
            </p>
            <div
              className="mono"
              style={{
                fontSize: '2.2rem',
                fontWeight: 700,
                letterSpacing: '0.28em',
                textAlign: 'center',
                padding: '1rem',
                borderRadius: 'var(--radius-md)',
                background: 'var(--bg-surface)',
                border: '2px solid var(--accent-teal-deep)',
                color: 'var(--accent-teal-deep)',
              }}
            >
              {otpModal.otp}
            </div>
          </div>
        )}
      </ModalDialog>
    </AppShell>
  );
}
