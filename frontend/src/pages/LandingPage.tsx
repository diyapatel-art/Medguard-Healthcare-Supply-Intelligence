import { Link } from 'react-router-dom';
import { motion, useReducedMotion } from 'framer-motion';
import { Activity, ArrowRight, Clock, Compass, GitBranch, Network, ShieldCheck, Truck } from 'lucide-react';
import { LandingNetworkIllustration, MedicineCategoryIllustration } from '../components/illustrations/MedicalIcons';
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
            <span>{user ? 'Enter Workspace' : 'Sign In'}</span>
            <ArrowRight size={16} aria-hidden="true" />
          </Link>
        </div>
      </header>

      <main className="main-content" style={{ flex: 1, paddingBlock: '3.25rem', gap: '3.5rem' }}>
        {/* Hero Composition */}
        <section
          className="grid-2"
          style={{
            alignItems: 'center',
            gap: '2.5rem',
            background: 'var(--bg-surface)',
            border: '1px solid var(--border-subtle)',
            borderRadius: 'var(--radius-xl)',
            padding: 'clamp(1.75rem, 4vw, 3.25rem)',
            boxShadow: 'var(--shadow-soft)',
          }}
        >
          <motion.div
            initial={reducedMotion ? false : { opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: reducedMotion ? 0 : 0.35 }}
            style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.85rem', flexWrap: 'wrap' }}>
              <PipMascot mood="happy" size={82} />
              <div
                style={{
                  background: '#FFFFFF',
                  border: '1px solid var(--border-subtle)',
                  borderRadius: 'var(--radius-md)',
                  padding: '0.55rem 0.9rem',
                  fontSize: '0.85rem',
                  color: 'var(--text-secondary)',
                }}
              >
                <strong style={{ color: 'var(--accent-sage-deep)' }}>Hi, I’m PIP!</strong> I monitor medicine truth, expiry
                windows, and safe transfers across the network.
              </div>
            </div>

            <h1 className="display-serif" style={{ fontSize: 'clamp(2.2rem, 4.4vw, 3.4rem)', lineHeight: 1.1 }}>
              See the failure. Simulate the consequences.{' '}
              <span style={{ color: 'var(--accent-sage-deep)' }}>Prevent the shortage.</span>
            </h1>

            <p style={{ fontSize: '1.08rem', color: 'var(--text-secondary)', maxWidth: '58ch' }}>
              Rural and district clinics often run out of essential medicines while nearby hospitals hold unused surplus.
              MEDGUARD verifies inventory truth before predicting shortages, protects donor safety stocks during
              redistribution, and coordinates OTP-verified last-mile delivery.
            </p>

            <div style={{ display: 'flex', gap: '0.85rem', flexWrap: 'wrap', paddingTop: '0.25rem' }}>
              <Link to={portalTarget} className="btn btn-primary btn-lg">
                <span>{user ? 'Open Your Portal' : 'Enter MEDGUARD Demo'}</span>
                <ArrowRight size={18} aria-hidden="true" />
              </Link>
              <a href="#preview-modules" className="btn btn-secondary btn-lg">
                Explore Intelligence Suite
              </a>
            </div>
          </motion.div>

          <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '1rem' }}>
            <LandingNetworkIllustration />
            <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', justifyContent: 'center' }}>
              <MedicineCategoryIllustration storageRequirement="COLD_CHAIN" dosageForm="Vial" size={40} />
              <MedicineCategoryIllustration storageRequirement="AMBIENT" dosageForm="Capsule" size={40} />
              <MedicineCategoryIllustration storageRequirement="AMBIENT" dosageForm="Sachet" size={40} />
              <MedicineCategoryIllustration storageRequirement="AMBIENT" dosageForm="Inhaler" size={40} />
            </div>
          </div>
        </section>

        {/* Product Preview Section: 4 Intelligence Pillars */}
        <section id="preview-modules" style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
          <div style={{ maxWidth: '640px' }}>
            <span className="badge badge-info" style={{ marginBottom: '0.6rem' }}>Intelligence Modules</span>
            <h2 className="display-serif" style={{ fontSize: '1.9rem' }}>
              Decision support built on verified data, not blind averages
            </h2>
          </div>

          <div className="grid-2">
            <article className="card card-interactive">
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', marginBottom: '0.75rem' }}>
                <span className="badge badge-low"><Activity size={14} aria-hidden="true" /> Forecasting</span>
                <h3 style={{ fontSize: '1.15rem' }}>Predictive Stockout Intelligence</h3>
              </div>
              <p style={{ color: 'var(--text-secondary)', fontSize: '0.94rem', marginBottom: '0.9rem' }}>
                Calculates verified days-to-stockout using 30-day demand mean, variability (σ), supplier lead times,
                and incoming orders—explicitly excluding stale, invalid, or quarantined batches.
              </p>
              <div className="card-ivory" style={{ padding: '0.85rem 1rem', fontSize: '0.84rem' }}>
                <strong>Transparent output:</strong> Runway days, dynamic reorder point, assumptions, and model limitations.
              </div>
            </article>

            <article className="card card-interactive">
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', marginBottom: '0.75rem' }}>
                <span className="badge badge-info"><GitBranch size={14} aria-hidden="true" /> Redistribution</span>
                <h3 style={{ fontSize: '1.15rem' }}>Smart Redistribution &amp; Counterfactuals</h3>
              </div>
              <p style={{ color: 'var(--text-secondary)', fontSize: '0.94rem', marginBottom: '0.9rem' }}>
                Never drains a supplying clinic below its own safety stock and lead-time demand. Compares Do Nothing,
                Redistribute, Procure, and Hybrid strategies side-by-side.
              </p>
              <div className="card-ivory" style={{ padding: '0.85rem 1rem', fontSize: '0.84rem' }}>
                <strong>Strict guardrails:</strong> Enforces cold-chain capability, shelf life, and ranked rejection reasons.
              </div>
            </article>

            <article className="card card-interactive">
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', marginBottom: '0.75rem' }}>
                <span className="badge badge-moderate"><Clock size={14} aria-hidden="true" /> FEFO</span>
                <h3 style={{ fontSize: '1.15rem' }}>Expiry &amp; FEFO Intelligence</h3>
              </div>
              <p style={{ color: 'var(--text-secondary)', fontSize: '0.94rem', marginBottom: '0.9rem' }}>
                Identifies batches projected to expire unused before local consumption and recommends First-Expiry-First-Out
                redistribution only when the receiving clinic can safely consume them in time.
              </p>
              <div className="card-ivory" style={{ padding: '0.85rem 1rem', fontSize: '0.84rem' }}>
                <strong>Zero waste:</strong> Prevents sending expired or unconsumable short-dated batches across facilities.
              </div>
            </article>

            <article className="card card-interactive">
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', marginBottom: '0.75rem' }}>
                <span className="badge badge-low"><Network size={14} aria-hidden="true" /> 3D Twin</span>
                <h3 style={{ fontSize: '1.15rem' }}>Interactive 3D Supply Network &amp; Digital Twin</h3>
              </div>
              <p style={{ color: 'var(--text-secondary)', fontSize: '0.94rem', marginBottom: '0.9rem' }}>
                Stress-test demand spikes, supplier delays, and central warehouse outages in an interactive Three.js supply
                topology with an accessible 2D OpenStreetMap equivalent.
              </p>
              <div className="card-ivory" style={{ padding: '0.85rem 1rem', fontSize: '0.84rem' }}>
                <strong>Before vs After:</strong> Compares baseline, disruption impact, and automated redistribution mitigation.
              </div>
            </article>
          </div>
        </section>

        {/* Three Role-Based Portals */}
        <section style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
          <h2 className="display-serif" style={{ fontSize: '1.75rem' }}>One unified platform, three dedicated portals</h2>
          <div className="grid-3">
            <article className="card">
              <h3 style={{ fontSize: '1.05rem', color: 'var(--accent-sage-deep)', marginBottom: '0.45rem' }}>
                Admin Command Centre
              </h3>
              <p style={{ fontSize: '0.9rem', color: 'var(--text-secondary)' }}>
                Network-wide risk triage, transfer approvals, 3D Digital Twin simulations, Truth Engine oversight, and audit logs.
              </p>
            </article>
            <article className="card">
              <h3 style={{ fontSize: '1.05rem', color: 'var(--accent-teal-deep)', marginBottom: '0.45rem' }}>
                Healthcare Facility Portal
              </h3>
              <p style={{ fontSize: '0.9rem', color: 'var(--text-secondary)' }}>
                Batch inventory cards, physical count verification, 21-day consumption curves, transfer requests, and OTP handover codes.
              </p>
            </article>
            <article className="card">
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', marginBottom: '0.45rem' }}>
                <Compass size={17} aria-hidden="true" style={{ color: 'var(--accent-sage-deep)' }} />
                <h3 style={{ fontSize: '1.05rem', color: 'var(--accent-sage-deep)' }}>Mobile-First Courier Portal</h3>
              </div>
              <p style={{ fontSize: '0.9rem', color: 'var(--text-secondary)' }}>
                Privacy-preserving zone offers, atomic race-safe claiming, cold-chain certification checks, and OTP delivery confirmation.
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
