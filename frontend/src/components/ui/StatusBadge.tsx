import { AlertTriangle, CheckCircle2, Info, ShieldAlert } from 'lucide-react';

export function StatusBadge({ status }: { status: string }) {
  const normalized = status.toUpperCase();

  let cls = 'badge-info';
  let Icon = Info;

  if (
    ['CRITICAL', 'EXPIRED', 'INVALID', 'DISRUPTED', 'FAILED', 'REJECTED', 'DENIED', 'IMPOSSIBLE_STOCK', 'EXPIRY_CONTRADICTION'].includes(
      normalized,
    )
  ) {
    cls = 'badge-critical';
    Icon = ShieldAlert;
  } else if (
    ['HIGH', 'AT_RISK', 'QUARANTINED', 'STALE', 'UNUSUAL_STOCK_JUMP', 'DUPLICATE_TRANSACTION', 'STALE_INVENTORY', 'CANCELLED'].includes(
      normalized,
    )
  ) {
    cls = 'badge-high';
    Icon = AlertTriangle;
  } else if (['MODERATE', 'INSUFFICIENT_DATA', 'PENDING_APPROVAL', 'OFFERED', 'ACCEPTED', 'PICKED_UP', 'IN_TRANSIT', 'DISPATCHED', 'OPEN', 'MEDIUM'].includes(normalized)) {
    cls = 'badge-moderate';
    Icon = AlertTriangle;
  } else if (['EXPECTED', 'INFO'].includes(normalized)) {
    cls = 'badge-info';
    Icon = Info;
  } else if (['LOW', 'CONFIRMED', 'VERIFIED', 'COMPLETED', 'DELIVERED', 'APPROVED', 'RESOLVED', 'SUCCESS', 'REDUCED_VIA_FEFO', 'NONE'].includes(normalized)) {
    cls = 'badge-low';
    Icon = CheckCircle2;
  }

  return (
    <span className={`badge ${cls}`}>
      <Icon size={13} aria-hidden="true" />
      <span>{status.replace(/_/g, ' ')}</span>
    </span>
  );
}
