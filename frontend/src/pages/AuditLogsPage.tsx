import { useCallback, useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { medguardApi } from '../api/medguardApi';
import { AppShell } from '../components/layout/AppShell';
import { PipBanner } from '../components/mascot/PipBanner';
import { EmptyPanel, ErrorPanel, LoadingPanel } from '../components/ui/StatePanels';
import { StatusBadge } from '../components/ui/StatusBadge';
import type { AuditLogItem } from '../types/api';

export function AuditLogsPage() {
  const [logs, setLogs] = useState<AuditLogItem[]>([]);
  const [filterAction, setFilterAction] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadLogs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setLogs(await medguardApi.listAuditLogs(200));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to fetch audit logs.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadLogs();
  }, [loadLogs]);

  const filtered = filterAction
    ? logs.filter((l) => l.action.toLowerCase().includes(filterAction.toLowerCase()))
    : logs;

  return (
    <AppShell title="Security Audit Logs">
      <PipBanner
        mood="guiding"
        eyebrow="PIP · Security & Traceability"
        title={`Showing ${filtered.length} immutable audit ${filtered.length === 1 ? 'record' : 'records'}.`}
        message="Every login, Truth Engine override, transfer approval, OTP verification, and Digital Twin simulation is recorded permanently on the backend."
        size="sm"
      />

      <div className="card" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-end', gap: '1rem', flexWrap: 'wrap' }}>
        <div className="form-field" style={{ minWidth: '260px', flex: 1 }}>
          <label htmlFor="audit-filter">Filter by action name</label>
          <input
            id="audit-filter"
            className="input"
            placeholder="e.g., TRUTH_ENGINE, DELIVERY, AUTH"
            value={filterAction}
            onChange={(e) => setFilterAction(e.target.value)}
          />
        </div>
        <button type="button" className="btn btn-secondary" onClick={loadLogs}>
          <RefreshCw size={16} aria-hidden="true" />
          <span>Refresh Logs</span>
        </button>
      </div>

      {loading && <LoadingPanel label="Loading immutable audit logs..." />}
      {error && <ErrorPanel message={error} onRetry={loadLogs} />}
      {!loading && !error && filtered.length === 0 && (
        <EmptyPanel title="No audit events found" description="No recorded events match your search filter." />
      )}

      {!loading && !error && filtered.length > 0 && (
        <section className="card">
          <div className="table-wrap">
            <table className="data-table">
              <caption>Immutable security and operational audit trail (Admin only)</caption>
              <thead>
                <tr>
                  <th scope="col">Timestamp</th>
                  <th scope="col">Action</th>
                  <th scope="col">Role</th>
                  <th scope="col">Entity</th>
                  <th scope="col">Outcome</th>
                  <th scope="col">Details</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((item) => (
                  <tr key={item.id}>
                    <td className="mono">{new Date(item.created_at).toLocaleString()}</td>
                    <td className="mono">{item.action}</td>
                    <td>{item.actor_role}</td>
                    <td className="mono">{item.entity_type} #{item.entity_id}</td>
                    <td><StatusBadge status={item.outcome} /></td>
                    <td className="mono" style={{ maxWidth: '380px', wordBreak: 'break-word' }}>{item.details_json}</td>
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
