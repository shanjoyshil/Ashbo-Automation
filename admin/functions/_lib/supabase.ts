// Server-side Supabase helpers. The service-role key is read from server env
// only and is never returned in responses or written to logs.

import { HttpError, readJsonSafely } from './http.ts';
import type { AdminEnv, AdminUser } from './types.ts';

export interface SupabaseConfig {
  baseUrl: string;
  serviceKey: string;
}

export function getSupabaseConfig(env: AdminEnv): SupabaseConfig | null {
  const rawUrl = (env.SUPABASE_URL || '').trim();
  const serviceKey = (env.SUPABASE_SERVICE_ROLE_KEY || '').trim();
  if (!rawUrl || !serviceKey) return null;

  let parsed: URL;
  try {
    parsed = new URL(rawUrl);
  } catch {
    return null;
  }
  if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') return null;

  return {
    baseUrl: rawUrl.replace(/\/+$/, ''),
    serviceKey,
  };
}

function requireConfig(env: AdminEnv): SupabaseConfig {
  const config = getSupabaseConfig(env);
  if (!config) {
    throw new HttpError(500, 'Admin API is not configured.', 'config_error');
  }
  return config;
}

interface SupabaseRequestOptions {
  method?: string;
  body?: unknown;
  headers?: Record<string, string>;
  useServiceAuth?: boolean;
  accessToken?: string;
}

/**
 * Low-level fetch against the Supabase project with server-side defaults.
 * Never log headers or the service key.
 */
export async function supabaseFetch(
  env: AdminEnv,
  path: string,
  options: SupabaseRequestOptions = {},
): Promise<Response> {
  const config = requireConfig(env);
  const headers: Record<string, string> = {
    apikey: config.serviceKey,
    Accept: 'application/json',
  };

  if (options.useServiceAuth === false) {
    if (options.accessToken) headers.Authorization = `Bearer ${options.accessToken}`;
  } else {
    headers.Authorization = `Bearer ${config.serviceKey}`;
  }

  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }
  if (options.headers) Object.assign(headers, options.headers);

  try {
    return await fetch(`${config.baseUrl}${path}`, {
      method: options.method || 'GET',
      headers,
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    });
  } catch {
    throw new HttpError(503, 'Authentication service is unavailable.', 'service_unavailable');
  }
}

/** REST call using the service-role key. Service-role bypasses RLS server-side. */
export function restFetch(
  env: AdminEnv,
  path: string,
  options: Omit<SupabaseRequestOptions, 'useServiceAuth' | 'accessToken'> = {},
): Promise<Response> {
  return supabaseFetch(env, `/rest/v1${path}`, options);
}

/** Auth Admin API call using the service-role key. */
export function authAdminFetch(
  env: AdminEnv,
  path: string,
  options: Omit<SupabaseRequestOptions, 'useServiceAuth' | 'accessToken'> = {},
): Promise<Response> {
  return supabaseFetch(env, `/auth/v1${path}`, options);
}

export function normalizeProfile(row: unknown): AdminUser | null {
  if (!row || typeof row !== 'object' || Array.isArray(row)) return null;
  const record = row as Record<string, unknown>;
  if (typeof record.id !== 'string' || !record.id) return null;
  if (record.role !== 'admin' && record.role !== 'user') return null;

  return {
    id: record.id,
    username: typeof record.username === 'string' ? record.username : '',
    email: typeof record.email === 'string' ? record.email : '',
    role: record.role,
    is_active: record.is_active === true,
  };
}

export async function fetchProfileById(env: AdminEnv, userId: string): Promise<AdminUser | null> {
  const res = await restFetch(
    env,
    `/profiles?id=eq.${encodeURIComponent(userId)}&select=id,username,email,role,is_active&limit=1`,
  );
  if (!res.ok) {
    console.error(`Profile lookup failed with Supabase status ${res.status}`);
    throw new HttpError(503, 'Authentication service is unavailable.', 'service_unavailable');
  }
  const rows = await readJsonSafely(res);
  if (!Array.isArray(rows) || rows.length === 0) return null;
  return normalizeProfile(rows[0]);
}

export interface PortalAuthResult {
  ok: boolean;
  status?: number;
  error?: string;
  code?: string;
  user?: AdminUser;
  accessToken?: string;
}

export interface AdminAuthResult {
  ok: boolean;
  status?: number;
  error?: string;
  admin?: AdminUser;
  accessToken?: string;
}

/**
 * Verify a Supabase access token server-side, then load the caller's profile
 * and require an active account (admin or normal user). Used by /api/session
 * so the login page can redirect each role to the right destination.
 */
export async function authenticatePortalUser(request: Request, env: AdminEnv): Promise<PortalAuthResult> {
  const header = (request.headers.get('authorization') || '').trim();
  const match = /^Bearer\s+(\S+)$/i.exec(header);
  if (!match) {
    return { ok: false, status: 401, error: 'Authentication required.', code: 'authentication_required' };
  }
  const accessToken = match[1];
  if (accessToken.length < 10 || accessToken.length > 8192) {
    return { ok: false, status: 401, error: 'Invalid or expired session.', code: 'invalid_session' };
  }

  const userRes = await supabaseFetch(env, '/auth/v1/user', {
    headers: { Authorization: `Bearer ${accessToken}` },
    useServiceAuth: false,
    accessToken,
  });

  if (userRes.status === 401 || userRes.status === 403) {
    return { ok: false, status: 401, error: 'Invalid or expired session.', code: 'invalid_session' };
  }
  if (!userRes.ok) {
    console.error(`Token verification failed with Supabase status ${userRes.status}`);
    return { ok: false, status: 503, error: 'Authentication service is unavailable.', code: 'service_unavailable' };
  }

  const user = await readJsonSafely(userRes);
  const userId = user && typeof user === 'object' ? (user as Record<string, unknown>).id : null;
  if (typeof userId !== 'string' || !userId) {
    return { ok: false, status: 401, error: 'Invalid or expired session.', code: 'invalid_session' };
  }

  const profile = await fetchProfileById(env, userId);
  if (!profile) {
    return {
      ok: false,
      status: 403,
      error: 'Your account profile is not set up. Please contact an administrator.',
      code: 'profile_missing',
    };
  }
  if (profile.is_active !== true) {
    return {
      ok: false,
      status: 403,
      error: 'Your account has been deactivated. Please contact an administrator.',
      code: 'account_inactive',
    };
  }

  return { ok: true, user: profile, accessToken };
}

/**
 * Verify a Supabase access token server-side, then require an active admin
 * profile. Every admin API request passes through this check.
 */
export async function authenticateAdmin(request: Request, env: AdminEnv): Promise<AdminAuthResult> {
  const result = await authenticatePortalUser(request, env);
  if (!result.ok || !result.user) {
    // Use one generic message so callers cannot distinguish role vs active state.
    if (result.status === 403) {
      return { ok: false, status: 403, error: 'Admin access required.' };
    }
    return { ok: false, status: result.status, error: result.error };
  }
  if (result.user.role !== 'admin') {
    return { ok: false, status: 403, error: 'Admin access required.' };
  }
  return { ok: true, admin: result.user, accessToken: result.accessToken };
}

export async function readSupabaseErrorInfo(
  response: Response,
): Promise<{ status: number; code: string; message: string }> {
  const data = await readJsonSafely(response);
  let code = '';
  let message = '';
  if (data && typeof data === 'object' && !Array.isArray(data)) {
    const record = data as Record<string, unknown>;
    if (typeof record.code === 'string') code = record.code;
    if (typeof record.error_code === 'string') code = record.error_code;
    if (typeof record.message === 'string') message = record.message;
    if (typeof record.msg === 'string' && !message) message = record.msg;
    if (typeof record.error_description === 'string' && !message) message = record.error_description;
    if (typeof record.error === 'string' && !message) message = record.error;
  }
  return { status: response.status, code, message };
}
