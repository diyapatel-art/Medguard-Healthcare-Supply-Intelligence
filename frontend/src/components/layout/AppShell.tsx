import React, { useEffect, useState } from 'react';
import { NavLink, useNavigate } from 'react-router-dom';
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion';
import {
  Activity,
  AlertTriangle,
  Boxes,
  Compass,
  FileCheck2,
  GitBranch,
  History,
  LogOut,
  Menu,
  Network,
  PackageCheck,
  ShieldCheck,
  Truck,
  X,
  type LucideIcon,
} from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import type { UserRole } from '../../types/api';

interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  roles: UserRole[];
}

const NAV_ITEMS: NavItem[] = [
  { to: '/admin', label: 'Command Centre', icon: Activity, roles: ['ADMIN'] },
  { to: '/network-3d', label: '3D Network & Twin', icon: Network, roles: ['ADMIN'] },
  { to: '/truth-engine', label: 'Inventory Truth Engine', icon: ShieldCheck, roles: ['ADMIN', 'FACILITY_STAFF'] },
  { to: '/intelligence', label: 'Stockout & Expiry Intelligence', icon: AlertTriangle, roles: ['ADMIN', 'FACILITY_STAFF'] },
  { to: '/redistribution', label: 'Redistribution & Compare', icon: GitBranch, roles: ['ADMIN', 'FACILITY_STAFF'] },
  { to: '/transfers', label: 'Transfers & Dispatch', icon: Truck, roles: ['ADMIN', 'FACILITY_STAFF'] },
  { to: '/audit-logs', label: 'Security Audit Logs', icon: History, roles: ['ADMIN'] },
  { to: '/facility', label: 'Facility Workspace', icon: Boxes, roles: ['FACILITY_STAFF'] },
  { to: '/courier', label: 'Courier Dispatch', icon: Compass, roles: ['COURIER'] },
];

export function AppShell({ title, children }: { title: string; children: React.ReactNode }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [isMobileViewport, setIsMobileViewport] = useState(
    () => typeof window !== 'undefined' && window.matchMedia('(max-width: 960px)').matches,
  );
  const prefersReducedMotion = useReducedMotion();

  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return;
    const mq = window.matchMedia('(max-width: 960px)');
    const syncViewport = () => {
      setIsMobileViewport(mq.matches);
      if (!mq.matches) setDrawerOpen(false);
    };
    syncViewport();
    mq.addEventListener('change', syncViewport);
    return () => mq.removeEventListener('change', syncViewport);
  }, []);

  useEffect(() => {
    if (!drawerOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setDrawerOpen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [drawerOpen]);

  if (!user) return null;

  const visibleNav = NAV_ITEMS.filter((item) => item.roles.includes(user.role));

  const handleLogout = () => {
    logout();
    navigate('/login');
  };

  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link visually-hidden">
        Skip to main content
      </a>

      <aside
        className={`sidebar ${drawerOpen ? 'open' : ''}`}
        aria-label="Portal navigation"
        aria-hidden={isMobileViewport && !drawerOpen}
      >
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <div className="brand-mark">
            <div className="brand-icon" aria-hidden="true">
              <ShieldCheck size={21} />
            </div>
            <div>
              <div className="brand-title">MEDGUARD</div>
              <div className="brand-sub">Care Supply Intelligence</div>
            </div>
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm mobile-menu-btn"
            onClick={() => setDrawerOpen(false)}
            aria-label="Close navigation menu"
          >
            <X size={16} aria-hidden="true" />
          </button>
        </div>

        <nav aria-label="Primary">
          <ul className="nav-list">
            {visibleNav.map((item) => {
              const Icon = item.icon;
              return (
                <li key={item.to}>
                  <NavLink
                    to={item.to}
                    end={item.to === '/admin' || item.to === '/facility' || item.to === '/courier'}
                    className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}
                    onClick={() => setDrawerOpen(false)}
                  >
                    <Icon size={18} aria-hidden={true} />
                    <span>{item.label}</span>
                  </NavLink>
                </li>
              );
            })}
          </ul>
        </nav>

        <div
          style={{
            marginTop: 'auto',
            padding: '1rem',
            borderRadius: 'var(--radius-md)',
            background: 'var(--bg-card)',
            border: '1px solid var(--border-subtle)',
          }}
        >
          <div style={{ fontSize: '0.88rem', color: 'var(--text-primary)', fontWeight: 700 }}>{user.full_name}</div>
          <div style={{ fontSize: '0.78rem', color: 'var(--accent-teal-deep)', fontWeight: 600, marginTop: '0.15rem' }}>
            {user.role.replace('_', ' ')}
          </div>
          {user.facility_name && (
            <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginTop: '0.2rem' }}>
              {user.facility_name}
            </div>
          )}
          <button type="button" className="btn btn-secondary btn-sm" style={{ width: '100%', marginTop: '0.85rem' }} onClick={handleLogout}>
            <LogOut size={15} aria-hidden="true" />
            <span>Sign out</span>
          </button>
        </div>
      </aside>

      <div className="main-column">
        <header className="topbar">
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.85rem' }}>
            <button
              type="button"
              className="btn btn-secondary btn-sm mobile-menu-btn"
              onClick={() => setDrawerOpen((v) => !v)}
              aria-expanded={drawerOpen}
              aria-label="Open navigation menu"
            >
              <Menu size={18} aria-hidden="true" />
            </button>
            <h1 style={{ fontSize: '1.35rem', fontWeight: 700 }}>{title}</h1>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem', flexWrap: 'wrap' }}>
            <span className="demo-pill" title="All facilities, stocks, and courier locations use synthetic demonstration data">
              <FileCheck2 size={14} aria-hidden="true" />
              <span>Synthetic Demo Network</span>
            </span>
            <span className="badge badge-low">
              <PackageCheck size={13} aria-hidden="true" />
              <span>{user.role.replace('_', ' ')}</span>
            </span>
          </div>
        </header>

        <main id="main-content" className="main-content" tabIndex={-1}>
          <AnimatePresence mode="wait">
            <motion.div
              key={title}
              initial={prefersReducedMotion ? false : { opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={prefersReducedMotion ? undefined : { opacity: 0, y: -4 }}
              transition={{ duration: prefersReducedMotion ? 0 : 0.2 }}
              style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-section)' }}
            >
              {children}
            </motion.div>
          </AnimatePresence>
        </main>
      </div>
    </div>
  );
}
