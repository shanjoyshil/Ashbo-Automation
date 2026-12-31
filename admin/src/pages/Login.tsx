import { useRef, useState, type FormEvent } from 'react';
import { Navigate } from 'react-router-dom';
import { getErrorMessage } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { isSupabaseConfigured } from '@/lib/supabase';

const PORTAL_NAME = 'Robi Credit operations (International Roaming)';
const DEVELOPER_NAME = 'Shanjoy Shil';
const DEVELOPER_EMAIL = 'shillsanjoy87@gmail.com';

function EyeIcon({ off = false }: { off?: boolean }) {
  return off ? (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M3 3l18 18" />
      <path d="M10.6 5.2A10.7 10.7 0 0 1 12 5c5 0 8.5 4.2 9.5 7-.4 1.1-1.3 2.6-2.6 3.9" />
      <path d="M6.4 6.7C4.3 8.1 2.9 10.1 2.5 12c1 2.8 4.5 7 9.5 7 1.6 0 3.1-.4 4.4-1.1" />
      <path d="M9.9 9.9a3 3 0 0 0 4.2 4.2" />
    </svg>
  ) : (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M2.5 12C3.5 9.2 7 5 12 5s8.5 4.2 9.5 7c-1 2.8-4.5 7-9.5 7s-8.5-4.2-9.5-7z" />
      <circle cx="12" cy="12" r="3" />
    </svg>
  );
}

export function Login() {
  const { user, loading: bootLoading, notice, login, clearNotice } = useAuth();
  const [identifier, setIdentifier] = useState('');
  const [password, setPassword] = useState('');
  const [remember, setRemember] = useState(true);
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const identifierRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    clearNotice();
    setError('');

    const id = identifier.trim();
    if (!id && !password) {
      setError('Enter your username or email and password.');
      identifierRef.current?.focus();
      return;
    }
    if (!id) {
      setError('Enter your username or email.');
      identifierRef.current?.focus();
      return;
    }
    if (!password) {
      setError('Enter your password.');
      passwordRef.current?.focus();
      return;
    }

    setSubmitting(true);
    try {
      await login(id, password, remember);
    } catch (err) {
      setError(getErrorMessage(err, 'Unable to sign in. Please try again.'));
      setPassword('');
      passwordRef.current?.focus();
    } finally {
      setSubmitting(false);
    }
  };

  if (bootLoading) {
    return (
      <div className="fb-login-page fb-login-loading">
        <div className="login-loading-card" role="status" aria-live="polite">
          <span className="spinner spinner-lg" aria-hidden="true" />
          <p className="login-loading-title">Restoring your session...</p>
          <p className="login-loading-sub">Checking your secure Admin Portal session.</p>
        </div>
      </div>
    );
  }

  if (user) {
    return <Navigate to="/dashboard" replace />;
  }

  return (
    <div className="fb-login-page">
      <main className="fb-login-main">
        <div className="fb-login-container">
          <section className="fb-login-brand" aria-label="Portal information">
            <span className="fb-login-badge">Admin Portal &bull; International Roaming</span>
            <h1 className="fb-login-title">Robi Credit operations</h1>
            <p className="fb-login-tagline">
              Operations Automation Portal helps administrators monitor report history, manage team
              accounts, and keep IR &amp; Payment reporting secure.
            </p>
          </section>

          <section className="fb-login-card-col" aria-labelledby="loginTitle">
            <div className="fb-login-card">
              <h2 id="loginTitle" className="fb-sr-only">
                Log in to {PORTAL_NAME}
              </h2>

              {notice && !error && (
                <div className="login-alert login-alert-warning" role="status">
                  <span aria-hidden="true">!</span>
                  <span>{notice}</span>
                </div>
              )}

              {!isSupabaseConfigured && (
                <div className="login-alert login-alert-warning" role="alert">
                  <span aria-hidden="true">!</span>
                  <span>
                    Admin panel is not configured. Copy <code>.env.example</code> to <code>.env</code> and
                    set <code>VITE_SUPABASE_URL</code> and <code>VITE_SUPABASE_ANON_KEY</code>.
                  </span>
                </div>
              )}

              {error && (
                <div className="login-alert login-alert-error" role="alert" id="loginError">
                  <span aria-hidden="true">!</span>
                  <span>{error}</span>
                </div>
              )}

              <form className="fb-login-form" onSubmit={handleSubmit} noValidate>
                <div className="fb-field">
                  <label htmlFor="login-identifier" className="fb-sr-only">
                    Username or email
                  </label>
                  <div className="fb-input-wrap">
                    <input
                      ref={identifierRef}
                      id="login-identifier"
                      name="identifier"
                      type="text"
                      autoComplete="username"
                      autoCapitalize="none"
                      spellCheck={false}
                      maxLength={254}
                      value={identifier}
                      onChange={(e) => setIdentifier(e.target.value)}
                      placeholder="Username or email address"
                      disabled={!isSupabaseConfigured || submitting}
                      autoFocus
                      required
                    />
                  </div>
                </div>

                <div className="fb-field">
                  <label htmlFor="login-password" className="fb-sr-only">
                    Password
                  </label>
                  <div className="fb-input-wrap">
                    <input
                      ref={passwordRef}
                      id="login-password"
                      name="password"
                      type={showPassword ? 'text' : 'password'}
                      autoComplete="current-password"
                      maxLength={256}
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="Password"
                      disabled={!isSupabaseConfigured || submitting}
                      required
                    />
                    <button
                      type="button"
                      className="fb-password-toggle"
                      onClick={() => setShowPassword((value) => !value)}
                      aria-label={showPassword ? 'Hide password' : 'Show password'}
                      aria-pressed={showPassword}
                      title={showPassword ? 'Hide password' : 'Show password'}
                      disabled={!isSupabaseConfigured || submitting}
                    >
                      <EyeIcon off={showPassword} />
                    </button>
                  </div>
                </div>

                <button
                  type="submit"
                  className="fb-btn-login"
                  disabled={!isSupabaseConfigured || submitting}
                  aria-busy={submitting}
                >
                  {submitting && <span className="spinner" aria-hidden="true" />}
                  <span>{submitting ? 'Logging in...' : 'Log In'}</span>
                </button>

                <div className="fb-login-options">
                  <label className="fb-check" htmlFor="login-remember">
                    <input
                      id="login-remember"
                      name="remember"
                      type="checkbox"
                      checked={remember}
                      onChange={(e) => setRemember(e.target.checked)}
                      disabled={!isSupabaseConfigured || submitting}
                    />
                    <span>Remember me</span>
                  </label>
                  <span className="fb-help" title="Contact your portal administrator to reset your password">
                    Forgotten password? Contact admin
                  </span>
                </div>
              </form>

              <div className="fb-divider" aria-hidden="true" />

              <p className="fb-login-note">
                Protected by Supabase authentication. Admin accounts open the Admin Dashboard;
                normal user accounts open the local report portal.
              </p>
            </div>

            <p className="fb-below-card">
              <strong>{PORTAL_NAME}</strong> &mdash; Authorized team members only.
            </p>
          </section>
        </div>
      </main>

      <footer className="fb-login-footer">
        <div className="fb-login-footer-inner">
          <div className="fb-login-footer-portal">
            {PORTAL_NAME} &bull; Operations Automation Portal
          </div>
          <div className="fb-login-footer-divider" aria-hidden="true" />
          <address className="fb-login-footer-dev">
            <span>
              Developed by <strong>{DEVELOPER_NAME}</strong>
            </span>
            <span aria-hidden="true">&middot;</span>
            <a href={`mailto:${DEVELOPER_EMAIL}`}>{DEVELOPER_EMAIL}</a>
          </address>
        </div>
      </footer>

      {submitting && (
        <div className="login-loading" role="status" aria-live="polite">
          <div className="login-loading-card">
            <span className="spinner spinner-lg" aria-hidden="true" />
            <p className="login-loading-title">Signing you in...</p>
            <p className="login-loading-sub">Please wait while we verify your account.</p>
          </div>
        </div>
      )}
    </div>
  );
}
