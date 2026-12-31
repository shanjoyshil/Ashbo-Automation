import { isSupabaseConfigured, supabase } from './supabase';
import { getEmailDomain, normalizeUsername, usernameToEmail } from './validation';

const API_BASE = (import.meta.env.VITE_ADMIN_API_URL || '/api').replace(/\/+$/, '');
const EMAIL_DOMAIN = getEmailDomain(import.meta.env.VITE_SUPABASE_EMAIL_DOMAIN);
/** Flask report portal base URL (used to hand off signed-in normal users). */
const PORTAL_URL = (import.meta.env.VITE_PORTAL_URL || 'http://127.0.0.1:5000').trim().replace(/\/+$/, '');

export type UserRole = 'admin' | 'user';

export interface AdminUser {
  id: string;
  username: string;
  email: string;
  role: UserRole;
  is_active: boolean;
}

export type HistoryCategory = 'IR' | 'Payment' | 'System';

export interface HistoryRecord {
  activity_id: string;
  user_id: string;
  username?: string;
  category: HistoryCategory;
  activity_type: 'Generate' | 'Upload' | 'Download' | 'Login' | 'Logout';
  input_filename: string | null;
  timestamp: string;
  status: 'Success' | 'Failed';
  duration_ms: number | null;
}

export class ApiError extends Error {
  status?: number;
  code?: string;

  constructor(message: string, status?: number, code?: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

export function getErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}

/* ------------------------------------------------------------------ */
/* Auth helpers                                                       */
/* ------------------------------------------------------------------ */

/** Convert a username or email identifier into the Supabase login email. */
export function authEmailFor(identifier: string): string {
  const trimmed = identifier.trim();
  if (!trimmed) return '';
  if (trimmed.includes('@')) return trimmed.toLowerCase();
  return usernameToEmail(trimmed, EMAIL_DOMAIN);
}

/** Synthetic login email shown when creating a normal user. */
export function portalEmailFor(username: string): string {
  return usernameToEmail(username, EMAIL_DOMAIN);
}

export { normalizeUsername };

export async function signIn(identifier: string, password: string) {
  if (!isSupabaseConfigured) {
    throw new ApiError('Admin panel is not configured. Set VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY.', 503);
  }

  const email = authEmailFor(identifier);
  if (!email) {
    throw new ApiError('Enter your username or email.', 400);
  }

  // No passwords or tokens are logged.
  let data: Awaited<ReturnType<typeof supabase.auth.signInWithPassword>>['data'];
  let error: Awaited<ReturnType<typeof supabase.auth.signInWithPassword>>['error'];
  try {
    ({ data, error } = await supabase.auth.signInWithPassword({ email, password }));
  } catch {
    throw new ApiError('Unable to reach the authentication service. Check your connection and try again.', 0, 'network_error');
  }
  if (error) {
    const message = error.message || '';
    if (/invalid login credentials/i.test(message)) {
      throw new ApiError('Invalid username/email or password. Please check your details and try again.', 401, 'invalid_credentials');
    }
    if (/banned/i.test(message)) {
      throw new ApiError('Your account has been deactivated. Please contact an administrator.', 403, 'account_inactive');
    }
    if (/email not confirmed/i.test(message)) {
      throw new ApiError('Your account is not confirmed yet. Please contact an administrator.', 403, 'email_not_confirmed');
    }
    if (/rate limit|too many/i.test(message)) {
      throw new ApiError('Too many sign-in attempts. Please wait a moment and try again.', 429, 'rate_limited');
    }
    throw new ApiError('Unable to sign in. Please try again.', 401);
  }
  return data;
}

/** Build the Flask portal handoff URL that carries the Supabase session in a URL fragment. */
export function buildPortalHandoffUrl(accessToken: string, refreshToken: string, remember: boolean): string {
  const fragment = new URLSearchParams({
    access_token: accessToken,
    refresh_token: refreshToken,
    remember: remember ? '1' : '0',
  }).toString();
  return `${PORTAL_URL}/login#${fragment}`;
}

export async function signOutLocal(): Promise<void> {
  try {
    await supabase.auth.signOut({ scope: 'local' });
  } catch {
    // Local session cleanup is best-effort; the app still clears its user state.
  }
}

export async function signOut(): Promise<void> {
  try {
    await request('/logout', { method: 'POST' });
  } catch {
    // Best-effort server-side revocation; always clear the local session.
  }
  await signOutLocal();
}

/* ------------------------------------------------------------------ */
/* Admin API request helper                                           */
/* ------------------------------------------------------------------ */

function defaultErrorMessage(status: number): string {
  if (status === 400) return 'Invalid request.';
  if (status === 401) return 'Your session has expired. Please sign in again.';
  if (status === 403) return 'You do not have permission to perform this action.';
  if (status === 404) return 'The requested item was not found.';
  if (status === 409) return 'That value is already in use.';
  if (status === 413) return 'Request is too large.';
  if (status === 503) return 'The service is temporarily unavailable. Please try again.';
  return 'Something went wrong. Please try again.';
}

async function request(path: string, init: RequestInit = {}, allowRefreshRetry = true): Promise<Response> {
  if (!isSupabaseConfigured) {
    throw new ApiError('Admin panel is not configured. Set VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY.', 503);
  }

  const { data: sessionData } = await supabase.auth.getSession();
  const session = sessionData.session;
  if (!session?.access_token) {
    window.dispatchEvent(new Event('admin:unauthorized'));
    throw new ApiError('Your session has expired. Please sign in again.', 401, 'unauthorized');
  }

  const headers = new Headers(init.headers);
  headers.set('Accept', 'application/json');
  if (init.body !== undefined && init.body !== null && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  headers.set('Authorization', `Bearer ${session.access_token}`);

  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, { ...init, headers });
  } catch {
    throw new ApiError('Unable to reach the server. Check your connection and try again.', 0, 'network_error');
  }

  if (res.status === 401 && allowRefreshRetry) {
    // Access token may have expired between refreshes; refresh once and retry.
    const { data: refreshed, error: refreshError } = await supabase.auth.refreshSession();
    if (!refreshError && refreshed.session?.access_token) {
      return request(path, init, false);
    }
  }

  if (!res.ok) {
    let payload: unknown = null;
    try {
      payload = await res.json();
    } catch {
      payload = null;
    }

    let message = defaultErrorMessage(res.status);
    let code: string | undefined;
    if (payload && typeof payload === 'object' && !Array.isArray(payload)) {
      const record = payload as Record<string, unknown>;
      if (typeof record.error === 'string' && record.error) message = record.error;
      if (typeof record.code === 'string') code = record.code;
    }

    if (res.status === 401) {
      window.dispatchEvent(new Event('admin:unauthorized'));
    }
    throw new ApiError(message, res.status, code);
  }

  return res;
}

/* ------------------------------------------------------------------ */
/* Admin API wrappers (Cloudflare Pages Functions)                     */
/* ------------------------------------------------------------------ */

export async function apiLogin() {
  const res = await request('/login', { method: 'POST' });
  return (await res.json()) as { user: AdminUser };
}

/**
 * Role lookup for any active account (admin or normal user). Used by the
 * login page to choose the role-based destination and reject inactive users.
 */
export async function apiSession() {
  const res = await request('/session', { method: 'POST' });
  return (await res.json()) as { user: AdminUser };
}

export async function apiMe() {
  const res = await request('/me');
  return (await res.json()) as { user: AdminUser };
}

export async function apiListUsers() {
  const res = await request('/users');
  return (await res.json()) as { users: AdminUser[] };
}

export async function apiCreateUser(payload: {
  username: string;
  password: string;
  role?: UserRole;
}) {
  const res = await request('/users', { method: 'POST', body: JSON.stringify(payload) });
  return (await res.json()) as { user: AdminUser };
}

export async function apiDeleteUser(userId: string) {
  const res = await request(`/users/${encodeURIComponent(userId)}`, { method: 'DELETE' });
  return (await res.json()) as { success: boolean; deleted_id: string };
}

export async function apiResetPassword(userId: string, password: string) {
  const res = await request(`/users/${encodeURIComponent(userId)}/reset-password`, {
    method: 'POST',
    body: JSON.stringify({ password }),
  });
  return (await res.json()) as { success: boolean };
}

export async function apiSetUserActive(userId: string, isActive: boolean) {
  const res = await request(`/users/${encodeURIComponent(userId)}/active`, {
    method: 'PATCH',
    body: JSON.stringify({ is_active: isActive }),
  });
  return (await res.json()) as { user: AdminUser };
}

export async function apiHistory(params?: {
  category?: HistoryCategory;
  userId?: string;
  dateFrom?: string;
  dateTo?: string;
}) {
  const qs = new URLSearchParams();
  if (params?.category) qs.set('category', params.category);
  if (params?.userId) qs.set('user_id', params.userId);
  if (params?.dateFrom) qs.set('from', params.dateFrom);
  if (params?.dateTo) qs.set('to', params.dateTo);
  const query = qs.toString();
  const res = await request(`/history${query ? `?${query}` : ''}`);
  return (await res.json()) as { records: HistoryRecord[] };
}

/**
 * Authenticated lookup of the free HTTPS download link for Operations_Automation_Portal.zip
 * (configured via PORTAL_DOWNLOAD_URL in Cloudflare Pages Variables).
 */
export async function apiDownloadPortal(): Promise<void> {
  const res = await request('/download-portal', { method: 'GET' });
  const data = (await res.json()) as { url?: string };
  if (!data?.url) {
    throw new ApiError('Portal download link is not available.', 503);
  }
  window.open(data.url, '_blank', 'noopener,noreferrer');
}
