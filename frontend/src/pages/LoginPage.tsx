import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ArrowLeft, Eye, EyeOff, Lock } from 'lucide-react';
import { ApiClientError } from '../api/client';
import { PipMascot } from '../components/mascot/PipMascot';
import { useAuth } from '../context/AuthContext';

const DEMO_ACCOUNTS = [
  { label: 'Command Admin', email: 'admin@medguard.demo', hint: 'Network oversight & Twin' },
  { label: 'Eastside PHC Staff', email: 'staff.phceast@medguard.demo', hint: 'Shortage & verification demo' },
  { label: 'Northview Hospital Staff', email: 'staff.dhnorth@medguard.demo', hint: 'Surplus donor facility' },
  { label: 'Courier (Cold-Chain)', email: 'courier.arjun@medguard.demo', hint: 'Certified cold van' },
  { label: 'Courier (Ambient)', email: 'courier.meera@medguard.demo', hint: 'Ambient motorbike' },
];

export function LoginPage() {
  const { user, login, sessionExpiredMessage, clearSessionMessage } = useAuth();
  const navigate = useNavigate();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [emailError, setEmailError] = useState<string | null>(null);
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!user) return;
    if (user.role === 'ADMIN') navigate('/admin', { replace: true });
    else if (user.role === 'FACILITY_STAFF') navigate('/facility', { replace: true });
    else if (user.role === 'COURIER') navigate('/courier', { replace: true });
  }, [user, navigate]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setEmailError(null);
    setPasswordError(null);
    clearSessionMessage();

    const trimmedEmail = email.trim();
    let hasValidationError = false;
    if (!trimmedEmail || !trimmedEmail.includes('@')) {
      setEmailError('Enter a valid work email address.');
      hasValidationError = true;
    }
    if (!password) {
      setPasswordError('Enter your password.');
      hasValidationError = true;
    }
    if (hasValidationError) return;

    setSubmitting(true);
    try {
      const loggedIn = await login(trimmedEmail, password);
      if (loggedIn.role === 'ADMIN') navigate('/admin');
      else if (loggedIn.role === 'FACILITY_STAFF') navigate('/facility');
      else navigate('/courier');
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(err.message);
      } else {
        setErrorMsg('Unable to connect to authentication service.');
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div style={{ minBlockSize: '100dvh', display: 'grid', placeItems: 'center', padding: '1.5rem', background: 'var(--bg-canvas)' }}>
      <div style={{ width: '100%', maxWidth: '520px', display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
        <Link to="/" className="btn btn-secondary btn-sm" style={{ alignSelf: 'flex-start' }}>
          <ArrowLeft size={15} aria-hidden="true" />
          <span>Back to MEDGUARD overview</span>
        </Link>

        <main className="card" style={{ padding: '2rem' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '1rem', marginBottom: '1.5rem' }}>
            <PipMascot mood={errorMsg ? 'alert' : 'guiding'} size={76} />
            <div>
              <h1 className="display-serif" style={{ fontSize: '1.6rem' }}>Welcome back</h1>
              <p className="field-hint">Sign in to access your role-scoped MEDGUARD workspace.</p>
            </div>
          </div>

          {(sessionExpiredMessage || errorMsg) && (
            <div
              role="alert"
              style={{
                background: 'var(--status-critical-bg)',
                border: '1px solid var(--status-critical-border)',
                color: 'var(--status-critical-fg)',
                padding: '0.85rem 1rem',
                borderRadius: 'var(--radius-sm)',
                fontSize: '0.9rem',
                marginBottom: '1.25rem',
              }}
            >
              {errorMsg || sessionExpiredMessage}
            </div>
          )}

          <form onSubmit={handleSubmit} className="form-grid" noValidate>
            <div className="form-field">
              <label htmlFor="login-email">Work email address</label>
              <input
                id="login-email"
                name="email"
                type="email"
                className="input"
                autoComplete="username"
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck={false}
                required
                aria-invalid={Boolean(emailError || errorMsg)}
                aria-describedby={emailError ? 'login-email-err' : undefined}
                value={email}
                onChange={(e) => {
                  setEmail(e.target.value);
                  if (emailError) setEmailError(null);
                  if (errorMsg) setErrorMsg(null);
                }}
              />
              {emailError && (
                <div id="login-email-err" role="alert" className="field-error">
                  {emailError}
                </div>
              )}
            </div>

            <div className="form-field">
              <label htmlFor="login-password">Password</label>
              <div style={{ display: 'flex', gap: '0.5rem' }}>
                <input
                  id="login-password"
                  name="password"
                  type={showPassword ? 'text' : 'password'}
                  className="input"
                  autoComplete="current-password"
                  required
                  aria-invalid={Boolean(passwordError || errorMsg)}
                  aria-describedby={passwordError ? 'login-password-err' : undefined}
                  value={password}
                  onChange={(e) => {
                    setPassword(e.target.value);
                    if (passwordError) setPasswordError(null);
                    if (errorMsg) setErrorMsg(null);
                  }}
                />
                <button
                  type="button"
                  className="btn btn-secondary"
                  aria-pressed={showPassword}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  onClick={() => setShowPassword((v) => !v)}
                >
                  {showPassword ? <EyeOff size={18} aria-hidden="true" /> : <Eye size={18} aria-hidden="true" />}
                </button>
              </div>
              {passwordError && (
                <div id="login-password-err" role="alert" className="field-error">
                  {passwordError}
                </div>
              )}
            </div>

            <button type="submit" className="btn btn-primary btn-lg" disabled={submitting}>
              <Lock size={17} aria-hidden="true" />
              <span>{submitting ? 'Signing in...' : 'Sign in to workspace'}</span>
            </button>
          </form>

          <section style={{ marginTop: '1.75rem', paddingTop: '1.25rem', borderTop: '1px solid var(--border-subtle)' }}>
            <h2 style={{ fontSize: '0.92rem', color: 'var(--text-primary)', marginBottom: '0.35rem' }}>
              Synthetic Demo Accounts
            </h2>
            <p className="field-hint" style={{ marginBottom: '0.85rem' }}>
              Select a persona to populate credentials (demo password: <code className="mono">MedGuard#Demo2026</code>).
            </p>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '0.55rem' }}>
              {DEMO_ACCOUNTS.map((acc) => (
                <button
                  key={acc.email}
                  type="button"
                  className="btn btn-secondary btn-sm"
                  style={{ justifyContent: 'flex-start', textAlign: 'left', height: 'auto', padding: '0.55rem 0.8rem' }}
                  onClick={() => {
                    setEmail(acc.email);
                    setPassword('MedGuard#Demo2026');
                    setEmailError(null);
                    setPasswordError(null);
                    setErrorMsg(null);
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 700, fontSize: '0.83rem' }}>{acc.label}</div>
                    <div style={{ fontSize: '0.73rem', color: 'var(--text-muted)', fontWeight: 400 }}>{acc.hint}</div>
                  </div>
                </button>
              ))}
            </div>
          </section>
        </main>
      </div>
    </div>
  );
}
