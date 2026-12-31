import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import {
  ApiError,
  apiSession,
  buildPortalHandoffUrl,
  getErrorMessage,
  signIn,
  signOut,
  signOutLocal,
  type AdminUser,
} from './api';
import {
  consumeHandoffFromHash,
  getRememberPreference,
  isSupabaseConfigured,
  setRememberPreference,
  supabase,
} from './supabase';

const INACTIVE_MESSAGE = 'Your account has been deactivated. Please contact an administrator.';
const RESTORE_MESSAGE = 'We could not restore your session. Please sign in again.';
const UNAUTHORIZED_MESSAGE = 'Your account is not authorized to access this portal.';

interface AuthContextValue {
  user: AdminUser | null;
  loading: boolean;
  notice: string;
  login: (identifier: string, password: string, remember?: boolean) => Promise<void>;
  logout: () => Promise<void>;
  clearNotice: () => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

/**
 * Hand an authenticated normal user over to the Flask report portal. The
 * Supabase session tokens travel only in the URL fragment (never sent to a
 * server), and the local Admin Panel session is cleared afterwards.
 */
async function handoffToPortal(remember: boolean): Promise<void> {
  const { data } = await supabase.auth.getSession();
  const session = data.session;
  if (!session?.access_token || !session.refresh_token) {
    await signOutLocal();
    throw new ApiError(RESTORE_MESSAGE, 401, 'missing_session');
  }
  const target = buildPortalHandoffUrl(session.access_token, session.refresh_token, remember);
  await signOutLocal();
  window.location.assign(target);
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AdminUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState('');

  useEffect(() => {
    if (!isSupabaseConfigured) {
      setLoading(false);
      return;
    }

    let cancelled = false;

    const { data: listener } = supabase.auth.onAuthStateChange((event) => {
      if (event === 'SIGNED_OUT' && !cancelled) {
        setUser(null);
      }
    });

    const onUnauthorized = () => {
      if (!cancelled) setUser(null);
    };
    window.addEventListener('admin:unauthorized', onUnauthorized);

    const bootstrap = async () => {
      try {
        // Admin SSO handoff from the Flask portal: tokens arrive in the URL fragment.
        const handoff = await consumeHandoffFromHash();
        if (handoff === 'error' && !cancelled) setNotice(RESTORE_MESSAGE);

        const { data, error } = await supabase.auth.getSession();
        if (error) throw error;
        if (!data.session) {
          if (!cancelled) setUser(null);
          return;
        }

        // The server verifies the token, active status and role on every call.
        const { user: profile } = await apiSession();
        if (cancelled) return;
        if (profile.role === 'admin' && profile.is_active) {
          setUser(profile);
        } else if (profile.role === 'user' && profile.is_active) {
          // A normal user session on the Admin Panel origin continues to the report portal.
          await handoffToPortal(getRememberPreference());
        } else {
          setUser(null);
          await signOutLocal();
        }
      } catch (error) {
        // Missing, expired, inactive, or unauthorized sessions never stay signed in.
        if (!cancelled) {
          if (error instanceof ApiError && error.code === 'account_inactive') {
            setNotice(INACTIVE_MESSAGE);
          } else if (error instanceof ApiError && error.code === 'profile_missing') {
            setNotice(error.message);
          }
          setUser(null);
          await signOutLocal();
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    };

    void bootstrap();

    return () => {
      cancelled = true;
      listener.subscription.unsubscribe();
      window.removeEventListener('admin:unauthorized', onUnauthorized);
    };
  }, []);

  const login = useCallback(async (identifier: string, password: string, remember = true) => {
    setNotice('');
    setRememberPreference(remember);
    await signIn(identifier, password);
    try {
      const { user: profile } = await apiSession();
      if (profile.is_active !== true) {
        throw new ApiError(INACTIVE_MESSAGE, 403, 'account_inactive');
      }
      if (profile.role === 'admin') {
        setUser(profile);
        return;
      }
      if (profile.role === 'user') {
        // Normal users continue to the existing Flask report portal.
        await handoffToPortal(remember);
        return;
      }
      throw new ApiError(UNAUTHORIZED_MESSAGE, 403, 'unauthorized_role');
    } catch (error) {
      // Do not keep a rejected Supabase session in the browser.
      await signOutLocal();
      throw error;
    }
  }, []);

  const logout = useCallback(async () => {
    try {
      await signOut();
    } finally {
      setUser(null);
      setNotice('');
    }
  }, []);

  const clearNotice = useCallback(() => setNotice(''), []);

  const value = useMemo<AuthContextValue>(
    () => ({ user, loading, notice, login, logout, clearNotice }),
    [user, loading, notice, login, logout, clearNotice],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used inside AuthProvider.');
  return context;
}

export { getErrorMessage };
