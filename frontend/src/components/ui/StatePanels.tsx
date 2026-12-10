import { AlertCircle, RefreshCw } from 'lucide-react';
import { PipMascot } from '../mascot/PipMascot';

export function LoadingPanel({ label = 'Loading healthcare supply intelligence...' }: { label?: string }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
      <p className="visually-hidden" role="status" aria-live="polite">
        {label}
      </p>
      <div className="card" aria-busy="true" aria-hidden="true" style={{ display: 'flex', alignItems: 'center', gap: '1.1rem' }}>
        <PipMascot mood="thinking" size={64} />
        <div style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: '0.55rem' }}>
          <div className="skeleton-block skeleton-shimmer" style={{ width: '38%', height: '18px' }} />
          <div className="skeleton-block skeleton-shimmer" style={{ width: '74%', height: '14px' }} />
        </div>
      </div>
      <div className="grid-2" aria-busy="true" aria-hidden="true">
        <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
          <div className="skeleton-block skeleton-shimmer" style={{ width: '48%', height: '18px' }} />
          <div className="skeleton-block skeleton-shimmer" style={{ width: '100%', height: '110px' }} />
        </div>
        <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
          <div className="skeleton-block skeleton-shimmer" style={{ width: '44%', height: '18px' }} />
          <div className="skeleton-block skeleton-shimmer" style={{ width: '100%', height: '110px' }} />
        </div>
      </div>
    </div>
  );
}

export function ErrorPanel({
  message,
  onRetry,
}: {
  message: string;
  onRetry?: () => void;
}) {
  return (
    <div
      className="card"
      role="alert"
      style={{
        borderColor: 'var(--status-critical-border)',
        background: 'var(--status-critical-bg)',
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
        gap: '1rem',
        flexWrap: 'wrap',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', color: 'var(--status-critical-fg)' }}>
        <AlertCircle size={20} aria-hidden="true" />
        <span style={{ fontWeight: 500 }}>{message}</span>
      </div>
      {onRetry && (
        <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>
          <RefreshCw size={14} aria-hidden="true" />
          <span>Retry</span>
        </button>
      )}
    </div>
  );
}

export function EmptyPanel({ title, description }: { title: string; description: string }) {
  return (
    <div className="card-ivory" style={{ textAlign: 'center', padding: '2.5rem 1.5rem', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '0.6rem' }}>
      <PipMascot mood="happy" size={82} />
      <h3 style={{ fontSize: '1.08rem', marginTop: '0.25rem' }}>{title}</h3>
      <p style={{ color: 'var(--text-secondary)', fontSize: '0.92rem', maxWidth: '48ch' }}>{description}</p>
    </div>
  );
}
