import { Link } from 'react-router-dom';
import { motion, useReducedMotion } from 'framer-motion';
import { Activity, ArrowRight, Clock, Compass, GitBranch, Network, ShieldCheck, Truck } from 'lucide-react';
import { LandingNetworkIllustration } from '../components/illustrations/MedicalIcons';
import { PipMascot } from '../components/mascot/PipMascot';
import { useAuth } from '../context/AuthContext';

export function LandingPage() {
  const { user } = useAuth();
  const reducedMotion = useReducedMotion();

  const portalTarget =
    user?.role === 'ADMIN'
      ? '/admin'
      : user?.role === 'FACILITY_STAFF'
        ? '/facility'
        : user?.role === 'COURIER'
          ? '/courier'
          : '/login';

  const exploreTarget = user ? (user.role === 'ADMIN' ? '/network-3d' : portalTarget) : '#network-overview';

  return (
    <div style={{ minBlockSize: '100dvh', display: 'flex', flexDirection: 'column', background: 'var(--bg-canvas)' }}>
      {/* Clean Editorial Header */}
      <header className="topbar" style={{ paddingBlock: '1rem' }}>
        <div className="brand-mark" style={{ padding: 0 }}>
          <div className="brand-icon" aria-hidden="true">
            <ShieldCheck size={22} />
          </div>
          <div>
            <div className="brand-title">MEDGUARD</div>
            <div className="brand-sub">Healthcare Supply Resilience Intelligence</div>
          </div>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.85rem', flexWrap: 'wrap' }}>
          <span className="demo-pill">Synthetic Demo Data Only</span>
          <Link to={portalTarget} className="btn btn-primary">
            <span>{user ? 'Open Workspace' : 'Sign in'}</span>
            <ArrowRight size={16} aria-hidden="true" />
          </Link>
        </div>
      </header>

      <main className="main-content" style={{ flex: 1, paddingBlock: 'clamp(1.75rem, 3.5vw, 3rem)', gap: '4rem' }}>
        {/* Focused First-Screen Hero */}
        <section
          className="grid-2"
          style={{
            alignItems: 'center',
            gap: '2.5rem',
            background: 'var(--bg-surface)',
            border: '1px solid var(--border-subtle)',
            borderRadius: 'var(--radius-xl)',
            padding: 'clamp(1.75rem, 4vw, 3.5rem)',
            boxShadow: 'var(--shadow-soft)',
          }}
        >
          <motion.div
            initial={reducedMotion ? false : { opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: reducedMotion ? 0 : 0.3 }}
            style={{ display: 'flex', flexDirection: 'column', gap: '1.35rem' }}
          >
            <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }} aria-label="Core capabilities">
              <span className="badge badge-low">Truth-Gated Inventory</span>
              <span className="badge badge-info">Reserve-Safe Transfers</span>
              <span className="badge badge-moderate">Digital Twin Simulation</span>
            </div>

            <h1 className="display-serif" style={{ fontSize: 'clamp(2.2rem, 4.3vw, 3.35rem)', lineHeight: 1.1 }}>
              Prevent medicine shortages{' '}
              <span style={{ color: 'var(--accent-sage-deep)' }}>before they happen.</span>
            </h1>

            <p style={{ fontSize: '1.08rem', color: 'var(--text-secondary)', maxWidth: '52ch', lineHeight: 1.6 }}>
              Detect inventory risks, simulate supply disruptions, and coordinate safer redistribution across
              healthcare facilities.
            </p>

            <div style={{ display: 'flex', gap: '0.85rem', flexWrap: 'wrap', paddingTop: '0.35rem' }}>
              {user ? (
                <Link to={exploreTarget} className="btn btn-primary btn-lg">
                  <span>Explore the Network</span>
                  <ArrowRight size={18} aria-hidden="true" />
                </Link>
              ) : (
                <a href="#network-overview" className="btn btn-primary btn-lg">
                  <span>Explore the Network</span>
                  <ArrowRight size={18} aria-hidden="true" />
                </a>
              )}
              <Link to={portalTarget} className="btn btn-secondary btn-lg">
                <span>{user ? 'Open Workspace' : 'Sign in'}</span>
              </Link>
            </div>
          </motion.div>

          <div style={{ display: 'flex', justifyContent: 'center' }}>
            <LandingNetworkIllustration />
          </div>
        </section>

        {/* Below-the-Fold Intelligence Modules & Role Architecture */}
        <section id="network-overview" style={{ display: 'flex', flexDirection: 'column', gap: '2rem', paddingTop: '0.5rem' }}>
          <div
            className="card"
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: '1.25rem',
              flexWrap: 'wrap',
              justifyContent: 'space-between',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: '1rem', flex: '1 1 320px' }}>
              <PipMascot mood="happy" size={70} />
              <div>
                <h2 className="display-serif" style={{ fontSize: '1.55rem' }}>
                  Verified supply intelligence across every clinic
                </h2>
                <p className="field-hint">
                  Deterministic Truth Engine gating, predictive runway horizons, and privacy-scoped dispatch in one platform.
                </p>
              </div>
            </div>
            <Link to={portalTarget} className="btn btn-secondary">
              <span>{user ? 'Enter Portal' : 'Open Demo Accounts'}</span>
              <ArrowRight size={15} aria-hidden="true" />
            </Link>
          </div>

          <div className="grid-2">
            <article className="card card-interactive">
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem', marginBottom: '0.5rem' }}>
                <span className="badge badge-low"><Activity size={13} aria-hidden="true" /> Forecasting</span>
                <h3 style={{ fontSize: '1.1rem' }}>Predictive Stockout &amp; Truth Engine</h3>
              </div>
              <p style={{ color: 'var(--text-secondary)', fontSize: '0.92rem' }}>
                Separates verified shelf runway from expected purchase orders while excluding negative, stale, or
                quarantined batches.
              </p>
            </article>

            <article className="card card-interactive">
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem', marginBottom: '0.5rem' }}>
                <span className="badge badge-info"><GitBranch size={13} aria-hidden="true" /> Redistribution</span>
                <h3 style={{ fontSize: '1.1rem' }}>Reserve-Safe Transfers &amp; Counterfactuals</h3>
              </div>
              <p style={{ color: 'var(--text-secondary)', fontSize: '0.92rem' }}>
                Protects donor safety stocks plus lead-time demand and compares Do Nothing, Redistribute, Procure, and
                Hybrid options.
              </p>
            </article>

            <article className="card card-interactive">
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem', marginBottom: '0.5rem' }}>
                <span className="badge badge-moderate"><Clock size={13} aria-hidden="true" /> FEFO</span>
                <h3 style={{ fontSize: '1.1rem' }}>Expiry &amp; Shelf-Life Safeguards</h3>
              </div>
              <p style={{ color: 'var(--text-secondary)', fontSize: '0.92rem' }}>
                Flags batches expiring before local burn and limits FEFO transfers strictly to what receiving clinics can
                consume safely.
              </p>
            </article>

            <article className="card card-interactive">
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem', marginBottom: '0.5rem' }}>
                <span className="badge badge-low"><Network size={13} aria-hidden="true" /> 3D Twin</span>
                <h3 style={{ fontSize: '1.1rem' }}>3D Network &amp; Digital Twin Simulator</h3>
              </div>
              <p style={{ color: 'var(--text-secondary)', fontSize: '0.92rem' }}>
                Stress-tests demand spikes, supplier delays, and hub outages across an interactive 3D topology and
                accessible 2D map.
              </p>
            </article>
          </div>

          <div className="grid-3">
            <article className="card">
              <h3 style={{ fontSize: '1.02rem', color: 'var(--accent-sage-deep)', marginBottom: '0.35rem' }}>
                Admin Command Centre
              </h3>
              <p style={{ fontSize: '0.88rem', color: 'var(--text-secondary)' }}>
                Network triage, transfer approvals, 3D Digital Twin simulations, and audit trails.
              </p>
            </article>
            <article className="card">
              <h3 style={{ fontSize: '1.02rem', color: 'var(--accent-teal-deep)', marginBottom: '0.35rem' }}>
                Healthcare Facility Portal
              </h3>
              <p style={{ fontSize: '0.88rem', color: 'var(--text-secondary)' }}>
                Batch inventory verification, consumption trends, stockout risks, and handover OTPs.
              </p>
            </article>
            <article className="card">
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', marginBottom: '0.35rem' }}>
                <Compass size={16} aria-hidden="true" style={{ color: 'var(--accent-sage-deep)' }} />
                <h3 style={{ fontSize: '1.02rem', color: 'var(--accent-sage-deep)' }}>Mobile-First Courier Portal</h3>
              </div>
              <p style={{ fontSize: '0.88rem', color: 'var(--text-secondary)' }}>
                Zone-only delivery offers, atomic acceptance, cold-chain gating, and OTP handover confirmation.
              </p>
            </article>
          </div>
        </section>
      </main>

      <footer
        style={{
          background: 'var(--bg-surface)',
          borderTop: '1px solid var(--border-subtle)',
          padding: '1.25rem 2rem',
          fontSize: '0.84rem',
          color: 'var(--text-muted)',
          display: 'flex',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: '0.75rem',
        }}
      >
        <span>
          <Truck size={14} aria-hidden="true" style={{ verticalAlign: 'text-bottom', marginRight: '0.4rem' }} />
          MEDGUARD — Healthcare Supply Resilience Intelligence Platform
        </span>
        <span>All facilities, inventory records, and courier locations are synthetic demonstration data.</span>
      </footer>
    </div>
  );
}
