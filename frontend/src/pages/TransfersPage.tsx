import React, { useCallback, useEffect, useState } from 'react';
import { Check, KeyRound, RefreshCw, RotateCcw, X } from 'lucide-react';
import { ApiClientError } from '../api/client';
import { medguardApi } from '../api/medguardApi';
import { AppShell } from '../components/layout/AppShell';
import { PipBanner } from '../components/mascot/PipBanner';
import { ModalDialog } from '../components/ui/ModalDialog';
import { EmptyPanel, ErrorPanel, LoadingPanel } from '../components/ui/StatePanels';
import { StatusBadge } from '../components/ui/StatusBadge';
import { useAuth } from '../context/AuthContext';
import type { DispatchMonitoringResponse, TransferRequestItem } from '../types/api';

export function TransfersPage() {
  const { user } = useAuth();
  const isAdmin = user?.role === 'ADMIN';

  const [transfers, setTransfers] = useState<TransferRequestItem[]>([]);
  const [monitoring, setMonitoring] = useState<DispatchMonitoringResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const [otpModalData, setOtpModalData] = useState<{
    transferId: number;
    jobCode: string;
    otp: string;
    status: string;
  } | null>(null);
  const [confirmOtpInput, setConfirmOtpInput] = useState('');
  const [otpErr, setOtpErr] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [xfers, mon] = await Promise.all([
        medguardApi.listTransfers(),
        isAdmin ? medguardApi.getDispatchMonitoring() : Promise.resolve(null),
      ]);
      setTransfers(xfers);
      setMonitoring(mon);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load transfers.');
    } finally {
      setLoading(false);
    }
  }, [isAdmin]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleReview = async (transferId: number, decision: 'APPROVED' | 'REJECTED') => {
    setFeedback(null);
    try {
      await medguardApi.reviewTransfer(
        transferId,
        decision,
        decision === 'APPROVED' ? 'Approved via MEDGUARD Command Centre' : 'Rejected by administrator',
      );
      setFeedback(`Transfer #${transferId} ${decision.toLowerCase()}.`);
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : 'Review failed.');
    }
  };

  const handleOpenOtp = async (transferId: number) => {
    setOtpErr(null);
    setConfirmOtpInput('');
    try {
      const res = await medguardApi.getHandoverOtp(transferId);
      setOtpModalData({
        transferId,
        jobCode: res.job_code,
        otp: res.handover_otp,
        status: res.status,
      });
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : 'Unable to fetch handover OTP.');
    }
  };

  const handleConfirmHandover = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!otpModalData) return;
    setOtpErr(null);
    try {
      const res = await medguardApi.confirmTransferHandover(otpModalData.transferId, confirmOtpInput.trim());
      setOtpModalData(null);
      setFeedback(`Your transfer has been successfully completed! Settled ${res.quantity_settled} units.`);
      await loadAll();
    } catch (err) {
      setOtpErr(err instanceof ApiClientError ? err.message : 'OTP confirmation failed.');
    }
  };

  const handleReassign = async (jobId: number) => {
    try {
      const res = await medguardApi.reassignDelivery(jobId, 'Reassigned via Command Centre');
      setFeedback(`Job #${jobId} re-offered to eligible couriers (attempt #${res.reassignment_count}).`);
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : 'Reassignment failed.');
    }
  };

  const handleAdminCancel = async (jobId: number) => {
    try {
      await medguardApi.cancelDelivery(jobId, 'Cancelled by administrator');
      setFeedback(`Delivery job #${jobId} cancelled and reserved stock released.`);
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : 'Cancellation failed.');
    }
  };

  const pendingCount = transfers.filter((t) => t.status === 'PENDING_APPROVAL').length;

  return (
    <AppShell title="Medicine Transfers & Dispatch Monitoring">
      <PipBanner
        mood={feedback ? 'celebrating' : pendingCount > 0 ? 'guiding' : 'happy'}
        eyebrow="PIP · Transfer & Handover Tracker"
        title={
          pendingCount > 0
            ? `${pendingCount} transfer ${pendingCount === 1 ? 'request awaits' : 'requests await'} administrator review.`
            : 'All transfer workflows and courier handovers are synchronized.'
        }
        message="Approved transfers atomically reserve source stock and dispatch eligible couriers. Receiving facilities verify physical arrival using a time-limited 6-digit OTP."
        size="sm"
        action={
          <button type="button" className="btn btn-secondary btn-sm" onClick={loadAll}>
            <RefreshCw size={15} aria-hidden="true" />
            <span>Refresh</span>
          </button>
        }
      />

      {feedback && (
        <div
          role="status"
          aria-live="polite"
          className="card"
          style={{
            borderColor: 'var(--status-healthy-border)',
            background: 'var(--status-healthy-bg)',
            color: 'var(--status-healthy-fg)',
          }}
        >
          {feedback}
        </div>
      )}

      {loading && <LoadingPanel label="Loading transfer requests and delivery tracking..." />}
      {error && <ErrorPanel message={error} onRetry={loadAll} />}

      {!loading && !error && transfers.length === 0 && (
        <EmptyPanel
          title="No transfer requests yet"
          description="Create a safe redistribution transfer from the Smart Redistribution page when a shortage is detected."
        />
      )}

      {!loading && !error && transfers.length > 0 && (
        <section className="card">
          <div className="table-wrap">
            <table className="data-table">
              <caption>Medicine transfer requests and delivery progress</caption>
              <thead>
                <tr>
                  <th scope="col">Code &amp; Urgency</th>
                  <th scope="col">Route</th>
                  <th scope="col">Medicine &amp; Qty</th>
                  <th scope="col">Status</th>
                  <th scope="col">Delivery Job</th>
                  <th scope="col">Actions</th>
                </tr>
              </thead>
              <tbody>
                {transfers.map((tr) => {
                  const canSeeOtp =
                    (isAdmin || user?.facility_id === tr.destination_facility_id) &&
                    tr.delivery_job_id !== null &&
                    !['CANCELLED', 'REJECTED', 'COMPLETED'].includes(tr.status);

                  return (
                    <tr key={tr.id}>
                      <td>
                        <div className="mono" style={{ fontWeight: 700 }}>{tr.request_code}</div>
                        <div style={{ marginTop: '0.25rem' }}><StatusBadge status={tr.urgency} /></div>
                      </td>
                      <td>
                        <div><strong>From:</strong> {tr.source_facility_name}</div>
                        <div><strong>To:</strong> {tr.destination_facility_name}</div>
                        {tr.estimated_distance_km && (
                          <div className="field-hint">{tr.estimated_distance_km} km · ~{tr.estimated_travel_minutes} min</div>
                        )}
                      </td>
                      <td>
                        <div style={{ fontWeight: 600 }}>{tr.medicine_name}</div>
                        <div className="mono">{tr.quantity_requested} units</div>
                      </td>
                      <td><StatusBadge status={tr.status} /></td>
                      <td>
                        {tr.delivery_job_status ? <StatusBadge status={tr.delivery_job_status} /> : <span className="field-hint">Not dispatched</span>}
                      </td>
                      <td>
                        <div style={{ display: 'flex', gap: '0.45rem', flexWrap: 'wrap' }}>
                          {isAdmin && tr.status === 'PENDING_APPROVAL' && (
                            <>
                              <button type="button" className="btn btn-primary btn-sm" onClick={() => handleReview(tr.id, 'APPROVED')}>
                                <Check size={14} aria-hidden="true" />
                                <span>Approve</span>
                              </button>
                              <button type="button" className="btn btn-danger btn-sm" onClick={() => handleReview(tr.id, 'REJECTED')}>
                                <X size={14} aria-hidden="true" />
                                <span>Reject</span>
                              </button>
                            </>
                          )}
                          {canSeeOtp && (
                            <button type="button" className="btn btn-teal btn-sm" onClick={() => handleOpenOtp(tr.id)}>
                              <KeyRound size={14} aria-hidden="true" />
                              <span>Handover OTP</span>
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {isAdmin && monitoring && monitoring.jobs.length > 0 && (
        <section className="card">
          <h2 style={{ fontSize: '1.12rem', marginBottom: '0.85rem' }}>Admin Courier Dispatch Monitoring</h2>
          <div className="table-wrap">
            <table className="data-table">
              <caption>Active and historical delivery jobs</caption>
              <thead>
                <tr>
                  <th scope="col">Job</th>
                  <th scope="col">Cargo</th>
                  <th scope="col">Courier</th>
                  <th scope="col">Status</th>
                  <th scope="col">Recent Events</th>
                  <th scope="col">Admin Controls</th>
                </tr>
              </thead>
              <tbody>
                {monitoring.jobs.map((job) => (
                  <tr key={job.id}>
                    <td className="mono">{job.job_code}</td>
                    <td>
                      <div>{job.medicine_name} ({job.package_units})</div>
                      <div className="field-hint">{job.source_facility_name} → {job.destination_facility_name}</div>
                    </td>
                    <td>{job.assigned_courier_name || <span className="field-hint">Unassigned (Offered)</span>}</td>
                    <td>
                      <StatusBadge status={job.status} />
                      {job.failure_reason && <div className="field-hint">{job.failure_reason}</div>}
                    </td>
                    <td style={{ fontSize: '0.82rem' }}>
                      {job.events.slice(-2).map((ev) => (
                        <div key={ev.id} className="mono">{ev.event_type}</div>
                      ))}
                    </td>
                    <td>
                      <div style={{ display: 'flex', gap: '0.45rem', flexWrap: 'wrap' }}>
                        {['FAILED', 'ACCEPTED'].includes(job.status) && (
                          <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleReassign(job.id)}>
                            <RotateCcw size={14} aria-hidden="true" />
                            <span>Reassign</span>
                          </button>
                        )}
                        {!['DELIVERED', 'CANCELLED'].includes(job.status) && (
                          <button type="button" className="btn btn-danger btn-sm" onClick={() => handleAdminCancel(job.id)}>
                            Cancel
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <ModalDialog
        open={Boolean(otpModalData)}
        onClose={() => setOtpModalData(null)}
        title="Receiving Facility Handover OTP"
      >
        {otpModalData && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
            <p style={{ fontSize: '0.92rem', color: 'var(--text-secondary)' }}>
              Share this 6-digit OTP with the assigned courier at physical handover for job{' '}
              <strong className="mono">{otpModalData.jobCode}</strong> (Status: {otpModalData.status}).
            </p>
            <div
              className="mono"
              style={{
                fontSize: '2.1rem',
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
              {otpModalData.otp}
            </div>

            {['PICKED_UP', 'IN_TRANSIT'].includes(otpModalData.status) && (
              <form onSubmit={handleConfirmHandover} className="form-grid" style={{ borderTop: '1px solid var(--border-subtle)', paddingTop: '1rem' }}>
                {otpErr && <div role="alert" className="field-error">{otpErr}</div>}
                <div className="form-field">
                  <label htmlFor="facility-confirm-otp">Or confirm handover directly as receiving facility</label>
                  <input
                    id="facility-confirm-otp"
                    type="text"
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    className="input mono"
                    placeholder="Enter 6-digit OTP"
                    required
                    value={confirmOtpInput}
                    onChange={(e) => setConfirmOtpInput(e.target.value)}
                  />
                </div>
                <button type="submit" className="btn btn-primary">Confirm Handover &amp; Settle Stock</button>
              </form>
            )}
          </div>
        )}
      </ModalDialog>
    </AppShell>
  );
}
