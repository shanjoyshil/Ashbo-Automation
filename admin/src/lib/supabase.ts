import { createClient, SupabaseClient } from '@supabase/supabase-js';

const supabaseUrl = (import.meta.env.VITE_SUPABASE_URL || '').trim();
const supabaseAnonKey = (import.meta.env.VITE_SUPABASE_ANON_KEY || '').trim();

/**
 * True only when both browser-safe Supabase env vars are present.
 * Missing config shows a clear message on the login page instead of crashing
 * the app with a blank screen.
 */
export const isSupabaseConfigured = Boolean(supabaseUrl && supabaseAnonKey);

/**
 * "Remember me" preference. When enabled (default) the Supabase session is
 * persisted in localStorage and survives browser restarts. When disabled the
 * session lives in sessionStorage only, so it survives refresh but ends when
 * the browser is closed. Passwords are never stored anywhere.
 */
const REMEMBER_KEY = 'rc_admin_remember';

export function setRememberPreference(remember: boolean): void {
  try {
    localStorage.setItem(REMEMBER_KEY, remember ? '1' : '0');
  } catch {
    // Storage may be unavailable (private mode); default persistence still works.
  }
}

export function getRememberPreference(): boolean {
  try {
    return localStorage.getItem(REMEMBER_KEY) !== '0';
  } catch {
    return true;
  }
}

function rememberEnabled(): boolean {
  try {
    return localStorage.getItem(REMEMBER_KEY) !== '0';
  } catch {
    return true;
  }
}

/**
 * Supabase auth storage adapter. Routes the session to localStorage when
 * "Remember me" is on and sessionStorage when it is off. Always clears both
 * copies on removal so a signed-out session can never be restored.
 */
const authStorage = {
  getItem(key: string): string | null {
    try {
      return rememberEnabled() ? localStorage.getItem(key) : sessionStorage.getItem(key);
    } catch {
      return null;
    }
  },
  setItem(key: string, value: string): void {
    try {
      if (rememberEnabled()) {
        sessionStorage.removeItem(key);
        localStorage.setItem(key, value);
      } else {
        localStorage.removeItem(key);
        sessionStorage.setItem(key, value);
      }
    } catch {
      // Ignore storage quota/availability errors.
    }
  },
  removeItem(key: string): void {
    try {
      localStorage.removeItem(key);
      sessionStorage.removeItem(key);
    } catch {
      // Ignore storage availability errors.
    }
  },
};

/**
 * Browser-side Supabase client using ONLY the anon (publishable) key.
 * The service-role key MUST NEVER be included here or in any frontend file.
 *
 * Sessions are persisted with automatic token refresh so an authenticated
 * admin stays signed in across tabs/refreshes. All Admin API requests still
 * re-verify the access token and active profile on the server.
 */
export const supabase: SupabaseClient = createClient(
  isSupabaseConfigured ? supabaseUrl : 'http://localhost:54321',
  isSupabaseConfigured ? supabaseAnonKey : 'missing-anon-key',
  {
    auth: {
      persistSession: true,
      autoRefreshToken: true,
      detectSessionInUrl: false,
      storage: authStorage,
    },
  },
);

export type HandoffOutcome = 'none' | 'success' | 'error';

let pendingHandoff: Promise<HandoffOutcome> | null = null;

/**
 * Admin SSO handoff from the Flask portal: tokens arrive in the URL fragment
 * (never sent to a server, never logged) and are exchanged for a local
 * Supabase browser session. The fragment is scrubbed immediately.
 *
 * The promise is memoized so React StrictMode double-effects cannot race.
 */
export function consumeHandoffFromHash(): Promise<HandoffOutcome> {
  if (pendingHandoff) return pendingHandoff;
  if (typeof window === 'undefined') return Promise.resolve('none');

  const raw = (window.location.hash || '').replace(/^#/, '');
  if (!raw) return Promise.resolve('none');

  let params: URLSearchParams;
  try {
    params = new URLSearchParams(raw);
  } catch {
    return Promise.resolve('none');
  }
  const accessToken = params.get('access_token');
  const refreshToken = params.get('refresh_token');
  if (!accessToken || !refreshToken) return Promise.resolve('none');

  try {
    window.history.replaceState(null, document.title, window.location.pathname + window.location.search);
  } catch {
    // History API unavailable; the fragment will still be ignored by routing.
  }
  setRememberPreference(params.get('remember') !== '0');

  pendingHandoff = supabase.auth
    .setSession({ access_token: accessToken, refresh_token: refreshToken })
    .then(async ({ error }) => {
      if (error) {
        await supabase.auth.signOut({ scope: 'local' }).catch(() => {});
        return 'error' as HandoffOutcome;
      }
      return 'success' as HandoffOutcome;
    })
    .catch(async () => {
      await supabase.auth.signOut({ scope: 'local' }).catch(() => {});
      return 'error' as HandoffOutcome;
    });
  return pendingHandoff;
}

export type { SupabaseClient, User, Session } from '@supabase/supabase-js';
