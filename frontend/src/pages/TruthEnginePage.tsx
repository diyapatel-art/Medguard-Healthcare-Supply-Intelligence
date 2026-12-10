import React, { useCallback, useEffect, useState } from 'react';
import { RefreshCw, ShieldAlert } from 'lucide-react';
import { ApiClientError } from '../api/client';
import { medguardApi } from '../api/medguardApi';
import { AppShell } from '../components/layout/AppShell';
import { PipBanner } from '../components/mascot/PipBanner';
import { ModalDialog } from '../components/ui/ModalDialog';
import { EmptyPanel, ErrorPanel, LoadingPanel } from '../components/ui/StatePanels';
import { StatusBadge } from '../components/ui/StatusBadge';
import { Toggletip } from '../components/ui/Toggletip';
import { useAuth } from '../context/AuthContext';
import type { InventoryRecord, TruthScanSummary, ValidationIssue } from '../types/api';

export function TruthEnginePage() {
  const { user } = useAuth();
  const [issues, setIssues] = useState<ValidationIssue[]>([]);
  const [inventory, setInventory] = useState<InventoryRecord[]>([]);
  const [statusFilter, setStatusFilter] = useState<'OPEN' | 'RESOLVED' | 'ALL'>('OPEN');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [scanResult, setScanResult] = useState<TruthScanSummary | null>(null);
  const [scanning, setScanning] = useState(false);

  const [resolvingIssue, setResolvingIssue] = useState<ValidationIssue | null>(null);
  const [resolutionNote, setResolutionNote] = useState('');
  const [correctedQty, setCorrectedQty] = useState('');
  const [resolveError, setResolveError] = useState<string | null>(null);
  const [resolvingSubmit, setResolvingSubmit] = useState(false);

  const [selectedRecordId, setSelectedRecordId] = useState<string>('');
  const [txRef, setTxRef] = useState(`TX-DEMO-${Math.floor(1000 + Math.random() * 9000)}`);
  const [txType, setTxType] = useState<'RECEIPT' | 'CONSUMPTION' | 'ADJUSTMENT'>('RECEIPT');
  const [txDelta, setTxDelta] = useState('25');
  const [hasDoc, setHasDoc] = useState(true);
  const [txNote, setTxNote] = useState('Manual inventory update');
  const [txFeedback, setTxFeedback] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);
  const [txSubmitting, setTxSubmitting] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [iss, inv] = await Promise.all([
        medguardApi.listValidationIssues(undefined, statusFilter === 'ALL' ? undefined : statusFilter),
        medguardApi.listInventory(),
      ]);
      setIssues(iss);
      setInventory(inv);
      if (inv.length > 0 && !selectedRecordId) {
        setSelectedRecordId(String(inv[0].id));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load Truth Engine data.');
    } finally {
      setLoading(false);
    }
  }, [statusFilter, selectedRecordId]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleRunScan = async () => {
    setScanning(true);
    try {
      const summary = await medguardApi.runTruthScan(
        user?.role === 'FACILITY_STAFF' ? user.facility_id ?? undefined : undefined,
      );
      setScanResult(summary);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Scan failed.');
    } finally {
      setScanning(false);
    }
  };

  const handleResolveSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!resolvingIssue) return;
    setResolveError(null);
    setResolvingSubmit(true);
    try {
      await medguardApi.resolveIssue(resolvingIssue.id, {
        resolution_status: 'RESOLVED',
        resolution_note: resolutionNote.trim(),
        corrected_quantity: correctedQty !== '' ? Number(correctedQty) : undefined,
      });
      setResolvingIssue(null);
      setResolutionNote('');
      setCorrectedQty('');
      await loadData();
    } catch (err) {
      setResolveError(err instanceof ApiClientError ? err.message : 'Failed to resolve issue.');
    } finally {
      setResolvingSubmit(false);
    }
  };

  const handleTransactionSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const rec = inventory.find((r) => String(r.id) === selectedRecordId);
    if (!rec) return;
    setTxFeedback(null);
    setTxSubmitting(true);
    try {
      const res = await medguardApi.createTransaction({
        transaction_ref: txRef.trim(),
        facility_id: rec.facility_id,
        medicine_id: rec.medicine_id,
        batch_id: rec.batch_id,
        transaction_type: txType,
        quantity_delta: Number(txDelta),
        has_supporting_document: hasDoc,
        reference_note: txNote.trim(),
      });
      const warnText = res.truth_engine_warnings.length
        ? ` Warning: ${res.truth_engine_warnings.join(' ')}`
        : '';
      setTxFeedback({
        kind: res.truth_engine_warnings.length ? 'err' : 'ok',
        text: `Transaction ${res.transaction_ref} recorded (${res.previous_quantity} -> ${res.new_quantity}).${warnText}`,
      });
      await loadData();
    } catch (err) {
      const msg = err instanceof ApiClientError ? err.message : 'Transaction rejected.';
      setTxFeedback({ kind: 'err', text: `Truth Engine Blocked: ${msg}` });
      await loadData();
    } finally {
      setTxSubmitting(false);
    }
  };

  const openCount = issues.filter((i) => i.status === 'OPEN').length;

  return (
    <AppShell title="Inventory Truth Engine">
      <PipBanner
        mood={openCount > 0 ? 'alert' : 'celebrating'}
        eyebrow="PIP · Data Integrity Shield"
        title={
          openCount > 0
            ? `${openCount} inventory reliability ${openCount === 1 ? 'issue requires' : 'issues require'} verification.`
            : 'All visible inventory records pass Truth Engine validation.'
        }
        message="MEDGUARD runs five deterministic integrity checks before any batch can be used for forecasting or redistribution: impossible stock, duplicate transactions, expiry contradictions, unexplained jumps, and stale records."
        size="sm"
        action={
          <div style={{ display: 'flex', gap: '0.6rem', alignItems: 'center', flexWrap: 'wrap' }}>
            <label htmlFor="issue-status-filter" className="visually-hidden">Filter validation issues by status</label>
            <select
              id="issue-status-filter"
              className="select"
              style={{ width: 'auto' }}
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as 'OPEN' | 'RESOLVED' | 'ALL')}
            >
              <option value="OPEN">Open Issues</option>
              <option value="RESOLVED">Resolved Issues</option>
              <option value="ALL">All Issues</option>
            </select>
            <button type="button" className="btn btn-primary btn-sm" onClick={handleRunScan} disabled={scanning}>
              <RefreshCw size={15} aria-hidden="true" />
              <span>{scanning ? 'Scanning...' : 'Run Truth Scan'}</span>
            </button>
          </div>
        }
      />

      {scanResult && (
        <div className="card" role="status" aria-live="polite" style={{ borderColor: 'var(--border-strong)', background: 'var(--status-info-bg)', color: 'var(--status-info-fg)' }}>
          <strong>Scan completed:</strong> {scanResult.records_scanned} records &amp; {scanResult.batches_scanned} batches checked ·{' '}
          {scanResult.new_issues_created} new issues flagged · {scanResult.total_open_issues} total open issues.
        </div>
      )}

      {loading && <LoadingPanel label="Inspecting Truth Engine validation ledger..." />}
      {error && <ErrorPanel message={error} onRetry={loadData} />}

      {!loading && !error && issues.length === 0 && (
        <EmptyPanel
          title="No validation issues in this view"
          description="All scanned batches and inventory records currently satisfy Truth Engine checks."
        />
      )}

      {!loading && !error && issues.length > 0 && (
        <section className="card">
          <div className="table-wrap table-compact">
            <table className="data-table">
              <caption>Detected inventory reliability issues</caption>
              <thead>
                <tr>
                  <th scope="col">Facility &amp; Medicine</th>
                  <th scope="col">Batch / Ref</th>
                  <th scope="col">Problem &amp; Severity</th>
                  <th scope="col">Explanation &amp; Recommended Action</th>
                  <th scope="col">Status</th>
                  <th scope="col">Action</th>
                </tr>
              </thead>
              <tbody>
                {issues.map((iss) => (
                  <tr key={iss.id}>
                    <td style={{ minWidth: '150px' }}>
                      <div style={{ fontWeight: 600 }}>{iss.facility_name}</div>
                      <div className="field-hint">{iss.medicine_name}</div>
                    </td>
                    <td className="mono" style={{ whiteSpace: 'nowrap' }}>{iss.batch_number || iss.transaction_ref || `Rec #${iss.inventory_record_id}`}</td>
                    <td>
                      <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: '0.35rem' }}>
                        <StatusBadge status={iss.issue_type} />
                        <StatusBadge status={iss.severity} />
                      </div>
                    </td>
                    <td style={{ minWidth: '210px', maxWidth: '300px' }}>
                      <div>{iss.explanation}</div>
                      <div className="field-hint" style={{ marginTop: '0.35rem' }}>
                        <strong>Recommended:</strong> {iss.recommended_action}
                      </div>
                    </td>
                    <td><StatusBadge status={iss.status} /></td>
                    <td>
                      {iss.status === 'OPEN' ? (
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={() => {
                            setResolvingIssue(iss);
                            setResolutionNote('');
                            setCorrectedQty('');
                            setResolveError(null);
                          }}
                        >
                          Resolve
                        </button>
                      ) : (
                        <span className="field-hint">{iss.resolution_note || 'Closed'}</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section className="card">
        <div className="card-header">
          <div>
            <h2 style={{ fontSize: '1.12rem' }}>
              Record Inventory Transaction
              <Toggletip
                label="Truth Engine Transaction Gate"
                text="Every stock receipt, consumption, or adjustment passes through atomic Truth Engine checks. Negative balances, duplicate IDs, and undocumented large jumps are intercepted automatically."
              />
            </h2>
            <p className="field-hint">
              Submit verified receipts/consumptions or test Truth Engine anomaly detection directly against the backend.
            </p>
          </div>
          <ShieldAlert size={22} aria-hidden="true" style={{ color: 'var(--accent-sage-deep)' }} />
        </div>

        {txFeedback && (
          <div
            role="status"
            aria-live="polite"
            style={{
              padding: '0.85rem 1rem',
              borderRadius: 'var(--radius-sm)',
              marginBottom: '1.15rem',
              background: txFeedback.kind === 'ok' ? 'var(--status-healthy-bg)' : 'var(--status-critical-bg)',
              border: `1px solid ${txFeedback.kind === 'ok' ? 'var(--status-healthy-border)' : 'var(--status-critical-border)'}`,
              color: txFeedback.kind === 'ok' ? 'var(--status-healthy-fg)' : 'var(--status-critical-fg)',
            }}
          >
            {txFeedback.text}
          </div>
        )}

        <form onSubmit={handleTransactionSubmit} className="grid-3">
          <div className="form-field">
            <label htmlFor="tx-record">Facility / Medicine / Batch</label>
            <select id="tx-record" className="select" value={selectedRecordId} onChange={(e) => setSelectedRecordId(e.target.value)}>
              {inventory.map((rec) => (
                <option key={rec.id} value={rec.id}>
                  {rec.facility_code} · {rec.medicine_code} · {rec.batch_number} (Qty: {rec.quantity_on_hand})
                </option>
              ))}
            </select>
          </div>

          <div className="form-field">
            <label htmlFor="tx-ref">Transaction Reference ID</label>
            <input id="tx-ref" className="input mono" required value={txRef} onChange={(e) => setTxRef(e.target.value)} />
          </div>

          <div className="form-field">
            <label htmlFor="tx-type">Transaction Type</label>
            <select id="tx-type" className="select" value={txType} onChange={(e) => setTxType(e.target.value as 'RECEIPT' | 'CONSUMPTION' | 'ADJUSTMENT')}>
              <option value="RECEIPT">RECEIPT (+)</option>
              <option value="CONSUMPTION">CONSUMPTION (-)</option>
              <option value="ADJUSTMENT">ADJUSTMENT (+/-)</option>
            </select>
          </div>

          <div className="form-field">
            <label htmlFor="tx-delta">Signed Quantity Delta</label>
            <input id="tx-delta" type="number" className="input" required value={txDelta} onChange={(e) => setTxDelta(e.target.value)} />
          </div>

          <div className="form-field">
            <label htmlFor="tx-note">Reference Note</label>
            <input id="tx-note" className="input" value={txNote} onChange={(e) => setTxNote(e.target.value)} />
          </div>

          <div className="form-field" style={{ justifyContent: 'flex-end' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.4rem' }}>
              <input id="tx-doc" type="checkbox" checked={hasDoc} onChange={(e) => setHasDoc(e.target.checked)} />
              <label htmlFor="tx-doc" style={{ margin: 0 }}>Has Supporting Receipt Document</label>
            </div>
            <button type="submit" className="btn btn-primary" disabled={txSubmitting || !selectedRecordId}>
              {txSubmitting ? 'Validating...' : 'Submit Transaction'}
            </button>
          </div>
        </form>
      </section>

      <ModalDialog
        open={Boolean(resolvingIssue)}
        onClose={() => setResolvingIssue(null)}
        title={resolvingIssue ? `Resolve ${resolvingIssue.issue_type}` : 'Resolve Issue'}
      >
        {resolvingIssue && (
          <form onSubmit={handleResolveSubmit} className="form-grid">
            <p style={{ fontSize: '0.92rem', color: 'var(--text-secondary)' }}>{resolvingIssue.explanation}</p>
            {resolveError && <div role="alert" className="field-error">{resolveError}</div>}
            <div className="form-field">
              <label htmlFor="resolve-qty">Corrected Physical Quantity (optional)</label>
              <input
                id="resolve-qty"
                type="number"
                min={0}
                className="input"
                value={correctedQty}
                onChange={(e) => setCorrectedQty(e.target.value)}
                placeholder="Leave blank to keep existing quantity"
              />
            </div>
            <div className="form-field">
              <label htmlFor="resolve-note">Resolution &amp; Verification Note (min 5 chars)</label>
              <textarea
                id="resolve-note"
                className="textarea"
                rows={3}
                required
                minLength={5}
                value={resolutionNote}
                onChange={(e) => setResolutionNote(e.target.value)}
              />
            </div>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.6rem' }}>
              <button type="button" className="btn btn-secondary" onClick={() => setResolvingIssue(null)}>Cancel</button>
              <button type="submit" className="btn btn-primary" disabled={resolvingSubmit}>
                {resolvingSubmit ? 'Saving...' : 'Confirm Resolution'}
              </button>
            </div>
          </form>
        )}
      </ModalDialog>
    </AppShell>
  );
}
