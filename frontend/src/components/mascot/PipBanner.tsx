import React from 'react';
import { PipMascot, type PipMood } from './PipMascot';

interface PipBannerProps {
  mood?: PipMood;
  eyebrow?: string;
  title: string;
  message: string;
  action?: React.ReactNode;
  size?: 'sm' | 'md';
}

/**
 * Contextual guidance card pairing PIP with real, backend-derived status messaging.
 */
export function PipBanner({
  mood = 'happy',
  eyebrow = 'PIP · Supply Guardian',
  title,
  message,
  action,
  size = 'md',
}: PipBannerProps) {
  const toneBorder =
    mood === 'alert'
      ? 'var(--status-high-border)'
      : mood === 'celebrating'
        ? 'var(--status-healthy-border)'
        : 'var(--border-subtle)';

  const toneBg =
    mood === 'alert'
      ? 'linear-gradient(135deg, #FFFFFF 0%, #FDF4EE 100%)'
      : mood === 'celebrating'
        ? 'linear-gradient(135deg, #FFFFFF 0%, #EEF6F0 100%)'
        : 'linear-gradient(135deg, #FFFFFF 0%, #FBF9F4 100%)';

  return (
    <aside
      aria-label={eyebrow}
      className="card"
      style={{
        background: toneBg,
        borderColor: toneBorder,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        gap: '1.25rem',
        flexWrap: 'wrap',
        padding: size === 'sm' ? '1rem 1.25rem' : '1.25rem 1.6rem',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: '1.1rem', flex: '1 1 320px' }}>
        <PipMascot mood={mood} size={size === 'sm' ? 68 : 88} />
        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.22rem' }}>
          <span
            style={{
              fontSize: '0.74rem',
              fontWeight: 700,
              letterSpacing: '0.06em',
              textTransform: 'uppercase',
              color: mood === 'alert' ? 'var(--status-high-fg)' : 'var(--accent-teal-deep)',
            }}
          >
            {eyebrow}
          </span>
          <h2 style={{ fontSize: size === 'sm' ? '1.02rem' : '1.18rem', fontWeight: 700 }}>{title}</h2>
          <p style={{ fontSize: '0.92rem', color: 'var(--text-secondary)', maxWidth: '64ch' }}>{message}</p>
        </div>
      </div>

      {action && <div style={{ display: 'flex', gap: '0.6rem', flexWrap: 'wrap' }}>{action}</div>}
    </aside>
  );
}
