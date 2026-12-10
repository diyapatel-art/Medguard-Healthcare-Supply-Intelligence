import React, { useEffect } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { AuthProvider, useAuth } from './context/AuthContext';
import { AdminCommandCentrePage } from './pages/AdminCommandCentrePage';
import { AuditLogsPage } from './pages/AuditLogsPage';
import { CourierPortalPage } from './pages/CourierPortalPage';
import { FacilityPortalPage } from './pages/FacilityPortalPage';
import { IntelligencePage } from './pages/IntelligencePage';
import { LandingPage } from './pages/LandingPage';
import { LoginPage } from './pages/LoginPage';
import { NetworkDigitalTwinPage } from './pages/NetworkDigitalTwinPage';
import { RedistributionPage } from './pages/RedistributionPage';
import { TransfersPage } from './pages/TransfersPage';
import { TruthEnginePage } from './pages/TruthEnginePage';
import type { UserRole } from './types/api';

const PAGE_TITLES: Record<string, string> = {
  '/': 'MEDGUARD | Healthcare Supply Resilience Intelligence',
  '/login': 'Sign In | MEDGUARD',
  '/admin': 'Admin Command Centre | MEDGUARD',
  '/network-3d': '3D Network & Digital Twin | MEDGUARD',
  '/truth-engine': 'Inventory Truth Engine | MEDGUARD',
  '/intelligence': 'Stockout & Expiry Intelligence | MEDGUARD',
  '/redistribution': 'Smart Redistribution & Counterfactuals | MEDGUARD',
  '/transfers': 'Transfers & Dispatch | MEDGUARD',
  '/audit-logs': 'Security Audit Logs | MEDGUARD',
  '/facility': 'Facility Portal | MEDGUARD',
  '/courier': 'Courier Dispatch Portal | MEDGUARD',
};

function RouteTitleSync() {
  const { pathname } = useLocation();
  useEffect(() => {
    document.title = PAGE_TITLES[pathname] || 'MEDGUARD';
  }, [pathname]);
  return null;
}

function defaultRouteForRole(role: UserRole): string {
  if (role === 'ADMIN') return '/admin';
  if (role === 'FACILITY_STAFF') return '/facility';
  return '/courier';
}

function ProtectedRoute({ allowedRoles, children }: { allowedRoles: UserRole[]; children: React.ReactNode }) {
  const { user, isLoading } = useAuth();

  if (isLoading) {
    return (
      <div style={{ minBlockSize: '100dvh', display: 'grid', placeItems: 'center' }} role="status">
        Verifying session...
      </div>
    );
  }
  if (!user) {
    return <Navigate to="/login" replace />;
  }
  if (!allowedRoles.includes(user.role)) {
    return <Navigate to={defaultRouteForRole(user.role)} replace />;
  }
  return <>{children}</>;
}

export function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <RouteTitleSync />
        <Routes>
          <Route path="/" element={<LandingPage />} />
          <Route path="/login" element={<LoginPage />} />

          <Route
            path="/admin"
            element={
              <ProtectedRoute allowedRoles={['ADMIN']}>
                <AdminCommandCentrePage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/network-3d"
            element={
              <ProtectedRoute allowedRoles={['ADMIN']}>
                <NetworkDigitalTwinPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/audit-logs"
            element={
              <ProtectedRoute allowedRoles={['ADMIN']}>
                <AuditLogsPage />
              </ProtectedRoute>
            }
          />

          <Route
            path="/facility"
            element={
              <ProtectedRoute allowedRoles={['FACILITY_STAFF']}>
                <FacilityPortalPage />
              </ProtectedRoute>
            }
          />

          <Route
            path="/truth-engine"
            element={
              <ProtectedRoute allowedRoles={['ADMIN', 'FACILITY_STAFF']}>
                <TruthEnginePage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/intelligence"
            element={
              <ProtectedRoute allowedRoles={['ADMIN', 'FACILITY_STAFF']}>
                <IntelligencePage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/redistribution"
            element={
              <ProtectedRoute allowedRoles={['ADMIN', 'FACILITY_STAFF']}>
                <RedistributionPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/transfers"
            element={
              <ProtectedRoute allowedRoles={['ADMIN', 'FACILITY_STAFF']}>
                <TransfersPage />
              </ProtectedRoute>
            }
          />

          <Route
            path="/courier"
            element={
              <ProtectedRoute allowedRoles={['COURIER']}>
                <CourierPortalPage />
              </ProtectedRoute>
            }
          />

          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  );
}

export default App;
