// Backend tests for the Admin API Cloudflare Pages Functions and retention
// worker. All Supabase calls are mocked at the fetch boundary; no network
// requests or real credentials are used.

import test, { type TestContext } from 'node:test';
import assert from 'node:assert/strict';

import { onRequest as middleware } from '../functions/_middleware.ts';
import { onRequest as loginHandler } from '../functions/api/login.ts';
import { onRequest as logoutHandler } from '../functions/api/logout.ts';
import { onRequest as meHandler } from '../functions/api/me.ts';
import { onRequest as sessionHandler } from '../functions/api/session.ts';
import { onRequest as usersHandler } from '../functions/api/users.ts';
import { onRequest as userDeleteHandler } from '../functions/api/users/[id].ts';
import { onRequest as activeHandler } from '../functions/api/users/[id]/active.ts';
import { onRequest as resetPasswordHandler } from '../functions/api/users/[id]/reset-password.ts';
import { onRequest as historyHandler } from '../functions/api/history.ts';
import { onRequest as cronHandler } from '../functions/cron/retention.ts';
import retentionWorker from '../cron-worker/src/index.ts';
import { retentionCutoff } from '../functions/_lib/retention.ts';
import type {
  AdminEnv,
  AdminRequestData,
  PagesContext,
  PagesFunction,
} from '../functions/_lib/types.ts';

const SERVICE_KEY = 'test-service-role-key-never-real';
const ADMIN_TOKEN = 'admin-access-token-123456';
const USER_TOKEN = 'normal-user-access-token-123456';
const INACTIVE_ADMIN_TOKEN = 'inactive-admin-token-123456';
const INVALID_TOKEN = 'invalid-token-123456';
const CRON_SECRET = 'test-cron-secret-value';

const ADMIN_ID = '11111111-1111-4111-8111-111111111111';
const USER_ID = '22222222-2222-4222-8222-222222222222';
const INACTIVE_ADMIN_ID = '33333333-3333-4333-8333-333333333333';
const SECOND_USER_ID = '44444444-4444-4444-8444-444444444444';

const BASE_ENV: AdminEnv = {
  SUPABASE_URL: 'https://supabase.test',
  SUPABASE_SERVICE_ROLE_KEY: SERVICE_KEY,
  PORTAL_EMAIL_DOMAIN: 'portal.local',
  CRON_SECRET,
};

interface ProfileRow {
  id: string;
  username: string;
  email: string;
  role: 'admin' | 'user';
  is_active: boolean;
  private_note?: string;
}

interface HistoryRow {
  activity_id: string;
  user_id: string;
  device_id: string;
  category: 'IR' | 'Payment';
  activity_type: 'Generate' | 'Upload' | 'Download' | 'Login' | 'Logout';
  input_filename: string | null;
  timestamp: string;
  status: 'Success' | 'Failed';
  duration_ms: number | null;
  error_summary: string | null;
  app_version: string;
  created_at: string;
}

interface AuthUserRow {
  id: string;
  email: string;
  password?: string;
}

interface RecordedRequest {
  url: URL;
  method: string;
  headers: Headers;
  body: any;
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

class MockSupabase {
  adminId = ADMIN_ID;
  profiles = new Map<string, ProfileRow>();
  authUsers = new Map<string, AuthUserRow>();
  history: HistoryRow[] = [];
  requests: RecordedRequest[] = [];

  profileInsertFailure = false;
  profileInsertStatusCode = 500;
  authCreateFailure = false;
  resetFailure = false;
  historyGetFailure = false;
  historyDeleteFailure = false;

  constructor() {
    const seedProfiles: ProfileRow[] = [
      {
        id: ADMIN_ID,
        username: 'admin',
        email: 'admin@portal.local',
        role: 'admin',
        is_active: true,
        private_note: 'admin-secret-note',
      },
      {
        id: USER_ID,
        username: 'user1',
        email: 'user1@portal.local',
        role: 'user',
        is_active: true,
        private_note: 'user-secret-note',
      },
      {
        id: INACTIVE_ADMIN_ID,
        username: 'admin2',
        email: 'admin2@portal.local',
        role: 'admin',
        is_active: false,
      },
      {
        id: SECOND_USER_ID,
        username: 'user2',
        email: 'user2@portal.local',
        role: 'user',
        is_active: false,
      },
    ];
    for (const profile of seedProfiles) this.profiles.set(profile.id, profile);

    for (const profile of seedProfiles) {
      this.authUsers.set(profile.id, { id: profile.id, email: profile.email });
    }

    this.history = [
      {
        activity_id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
        user_id: USER_ID,
        device_id: 'device-should-not-leak',
        category: 'IR',
        activity_type: 'Generate',
        input_filename: 'ir_report.xlsx',
        timestamp: '2026-12-30T08:00:00.000Z',
        status: 'Success',
        duration_ms: 1240,
        error_summary: 'PRIVATE ERROR TEXT',
        app_version: '1.4.2',
        created_at: '2026-12-30T08:00:01.000Z',
      },
      {
        activity_id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
        user_id: SECOND_USER_ID,
        device_id: 'device-should-not-leak',
        category: 'Payment',
        activity_type: 'Download',
        input_filename: 'payment_export.csv',
        timestamp: '2026-12-29T08:00:00.000Z',
        status: 'Failed',
        duration_ms: null,
        error_summary: 'PRIVATE ERROR TEXT',
        app_version: '1.4.2',
        created_at: '2026-12-29T08:00:01.000Z',
      },
      {
        activity_id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
        user_id: '99999999-9999-4999-8999-999999999999',
        device_id: 'device-should-not-leak',
        category: 'IR',
        activity_type: 'Upload',
        input_filename: null,
        timestamp: '2026-12-28T08:00:00.000Z',
        status: 'Success',
        duration_ms: 310,
        error_summary: null,
        app_version: '1.4.2',
        created_at: '2026-12-28T08:00:01.000Z',
      },
    ];
  }

  fetch = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const urlString = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
    const url = new URL(urlString);
    const method = (init?.method || 'GET').toUpperCase();
    const headers = new Headers(init?.headers || undefined);
    const rawBody = typeof init?.body === 'string' ? init.body : '';
    const body = rawBody ? JSON.parse(rawBody) : null;

    this.requests.push({ url, method, headers, body });

    if (headers.get('apikey') !== SERVICE_KEY) {
      return jsonResponse({ message: 'Invalid API key' }, 401);
    }

    const path = url.pathname;

    if (path === '/auth/v1/user' && method === 'GET') {
      const auth = headers.get('authorization') || '';
      const token = auth.replace(/^Bearer\s+/i, '');
      const tokenMap: Record<string, { id: string; email: string }> = {
        [ADMIN_TOKEN]: { id: ADMIN_ID, email: 'admin@portal.local' },
        [USER_TOKEN]: { id: USER_ID, email: 'user1@portal.local' },
        [INACTIVE_ADMIN_TOKEN]: { id: INACTIVE_ADMIN_ID, email: 'admin2@portal.local' },
      };
      const user = tokenMap[token];
      if (!user) return jsonResponse({ message: 'invalid JWT' }, 401);
      return jsonResponse(user);
    }

    if (path === '/auth/v1/logout' && method === 'POST') {
      const auth = headers.get('authorization') || '';
      if (!auth.startsWith('Bearer ')) return jsonResponse({ message: 'unauthorized' }, 401);
      return new Response(null, { status: 204 });
    }

    if (path === '/auth/v1/admin/users' && method === 'POST') {
      if (this.authCreateFailure) {
        return jsonResponse({ message: 'auth backend down' }, 500);
      }
      for (const existing of this.authUsers.values()) {
        if (existing.email.toLowerCase() === String(body?.email || '').toLowerCase()) {
          return jsonResponse(
            { error_code: 'email_exists', msg: 'A user with this email address has already been registered' },
            422,
          );
        }
      }
      const id = crypto.randomUUID();
      const newUser: AuthUserRow = { id, email: body.email, password: body.password };
      this.authUsers.set(id, newUser);
      return jsonResponse({ id, email: body.email, aud: 'authenticated' });
    }

    if (path.startsWith('/auth/v1/admin/users/')) {
      const targetId = decodeURIComponent(path.slice('/auth/v1/admin/users/'.length));
      const existing = this.authUsers.get(targetId);
      if (method === 'PUT') {
        if (this.resetFailure) return jsonResponse({ message: 'reset backend down' }, 500);
        if (!existing) return jsonResponse({ message: 'not found' }, 404);
        existing.password = body?.password;
        return jsonResponse({ id: targetId });
      }
      if (method === 'DELETE') {
        this.authUsers.delete(targetId);
        return jsonResponse({});
      }
    }

    if (path === '/rest/v1/profiles') {
      if (method === 'GET') {
        const idFilter = url.searchParams.get('id');
        const usernameFilter = url.searchParams.get('username');
        const emailFilter = url.searchParams.get('email');
        const roleFilter = url.searchParams.get('role');
        const activeFilter = url.searchParams.get('is_active');
        let rows = Array.from(this.profiles.values());

        if (idFilter?.startsWith('eq.')) {
          const id = decodeURIComponent(idFilter.slice(3));
          rows = rows.filter((p) => p.id === id);
        } else if (idFilter?.startsWith('in.(') && idFilter.endsWith(')')) {
          const ids = new Set(idFilter.slice(4, -1).split(','));
          rows = rows.filter((p) => ids.has(p.id));
        }
        if (usernameFilter?.startsWith('eq.')) {
          const value = decodeURIComponent(usernameFilter.slice(3));
          rows = rows.filter((p) => p.username === value);
        }
        if (emailFilter?.startsWith('eq.')) {
          const value = decodeURIComponent(emailFilter.slice(3));
          rows = rows.filter((p) => p.email === value);
        }
        if (roleFilter?.startsWith('eq.')) {
          const value = decodeURIComponent(roleFilter.slice(3));
          rows = rows.filter((p) => p.role === value);
        }
        if (activeFilter?.startsWith('eq.')) {
          const value = decodeURIComponent(activeFilter.slice(3)) === 'true';
          rows = rows.filter((p) => p.is_active === value);
        }
        return jsonResponse(rows);
      }

      if (method === 'POST') {
        if (this.profileInsertFailure) {
          return jsonResponse({ message: 'insert failed' }, this.profileInsertStatusCode);
        }
        for (const existing of this.profiles.values()) {
          if (existing.id !== body.id && (existing.username === body.username || existing.email === body.email)) {
            return jsonResponse({ code: '23505', message: 'duplicate key value violates unique constraint' }, 409);
          }
        }
        const profile: ProfileRow = {
          id: body.id,
          username: body.username,
          email: body.email,
          role: body.role,
          is_active: body.is_active,
        };
        this.profiles.set(profile.id, profile);
        return jsonResponse([profile], 201);
      }

      if (method === 'PATCH') {
        const idFilter = url.searchParams.get('id') || '';
        const id = decodeURIComponent(idFilter.replace(/^eq\./, ''));
        const existing = this.profiles.get(id);
        if (!existing) return jsonResponse([]);
        const updated: ProfileRow = { ...existing, is_active: Boolean(body?.is_active) };
        this.profiles.set(id, updated);
        return jsonResponse([updated]);
      }

      if (method === 'DELETE') {
        const idFilter = url.searchParams.get('id') || '';
        const id = decodeURIComponent(idFilter.replace(/^eq\./, ''));
        this.profiles.delete(id);
        return new Response(null, { status: 204 });
      }
    }

    if (path === '/rest/v1/report_history') {
      if (method === 'GET') {
        if (this.historyGetFailure) return jsonResponse({ message: 'read failed' }, 500);
        let rows = [...this.history];
        const category = url.searchParams.get('category');
        if (category?.startsWith('eq.')) {
          const value = category.slice(3);
          rows = rows.filter((row) => row.category === value);
        }
        const userId = url.searchParams.get('user_id');
        if (userId?.startsWith('eq.')) {
          const value = userId.slice(3);
          rows = rows.filter((row) => row.user_id === value);
        }
        const limit = Number(url.searchParams.get('limit') || '0');
        if (limit > 0) rows = rows.slice(0, limit);
        return jsonResponse(rows);
      }

      if (method === 'DELETE') {
        if (this.historyDeleteFailure) return jsonResponse({ message: 'delete failed' }, 500);
        const filter = url.searchParams.get('created_at') || '';
        const cutoff = decodeURIComponent(filter.replace(/^lt\./, ''));
        this.history = this.history.filter((row) => row.created_at >= cutoff);
        return new Response(null, { status: 204 });
      }
    }

    return jsonResponse({ message: `No mock for ${method} ${path}` }, 404);
  };
}

function installMock(t: TestContext): MockSupabase {
  const mock = new MockSupabase();
  const originalFetch = globalThis.fetch;
  globalThis.fetch = mock.fetch as typeof fetch;
  t.after(() => {
    globalThis.fetch = originalFetch;
  });
  return mock;
}

function apiRequest(
  path: string,
  options: { method?: string; token?: string | null; body?: unknown; rawBody?: string } = {},
): Request {
  const headers = new Headers();
  const token = options.token === undefined ? ADMIN_TOKEN : options.token;
  if (token) headers.set('Authorization', `Bearer ${token}`);
  if (options.body !== undefined || options.rawBody !== undefined) {
    headers.set('Content-Type', 'application/json');
  }
  return new Request(`https://admin.example${path}`, {
    method: options.method || 'GET',
    headers,
    body: options.rawBody !== undefined ? options.rawBody : options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });
}

function makeContext<E = AdminEnv>(
  request: Request,
  env: E,
  params: Record<string, string> = {},
  data: AdminRequestData = {},
): PagesContext<E, AdminRequestData> {
  return {
    request,
    env,
    params,
    data,
    waitUntil: () => {},
    next: async () => new Response(null, { status: 404 }),
  };
}

async function callApi(
  handler: PagesFunction,
  request: Request,
  env: AdminEnv = BASE_ENV,
  params: Record<string, string> = {},
): Promise<Response> {
  const context = makeContext(request, env, params);
  context.next = async () => handler(context);
  return middleware(context);
}

async function callPublic(handler: PagesFunction, request: Request, env: AdminEnv = BASE_ENV): Promise<Response> {
  const context = makeContext(request, env);
  return handler(context);
}

/* ------------------------------------------------------------------ */
/* Middleware / admin authentication                                   */
/* ------------------------------------------------------------------ */

test('middleware lets non-API paths pass through without auth or Supabase calls', async (t) => {
  const mock = installMock(t);
  const request = new Request('https://admin.example/index.html');
  const context = makeContext(request, BASE_ENV);
  context.next = async () => new Response('static', { status: 200 });

  const response = await middleware(context);
  assert.equal(response.status, 200);
  assert.equal(await response.text(), 'static');
  assert.equal(mock.requests.length, 0);
});

test('middleware requires a bearer token for /api/*', async (t) => {
  const mock = installMock(t);
  const response = await callApi(meHandler, apiRequest('/api/me', { token: null }));
  assert.equal(response.status, 401);
  assert.deepEqual(await response.json(), { error: 'Authentication required.' });
  assert.equal(response.headers.get('cache-control'), 'no-store');
  assert.equal(response.headers.get('x-content-type-options'), 'nosniff');
  assert.equal(mock.requests.length, 0);
});

test('middleware rejects malformed bearer tokens locally', async (t) => {
  const mock = installMock(t);
  const response = await callApi(meHandler, apiRequest('/api/me', { token: 'short' }));
  assert.equal(response.status, 401);
  assert.equal(mock.requests.length, 0);
});

test('middleware verifies JWT with Supabase Auth using service apikey and user token', async (t) => {
  const mock = installMock(t);
  const response = await callApi(meHandler, apiRequest('/api/me'), BASE_ENV);
  assert.equal(response.status, 200);

  const authCall = mock.requests.find((r) => r.url.pathname === '/auth/v1/user');
  assert.ok(authCall, 'expected /auth/v1/user call');
  assert.equal(authCall.headers.get('apikey'), SERVICE_KEY);
  assert.equal(authCall.headers.get('authorization'), `Bearer ${ADMIN_TOKEN}`);

  const profileCall = mock.requests.find((r) => r.url.pathname === '/rest/v1/profiles');
  assert.ok(profileCall, 'expected profile lookup');
  assert.equal(profileCall.headers.get('authorization'), `Bearer ${SERVICE_KEY}`);
  assert.equal(profileCall.url.searchParams.get('select'), 'id,username,email,role,is_active');
  assert.equal(profileCall.url.searchParams.get('id'), `eq.${ADMIN_ID}`);
});

test('middleware rejects invalid tokens with 401 generic error', async (t) => {
  const mock = installMock(t);
  const response = await callApi(meHandler, apiRequest('/api/me', { token: INVALID_TOKEN }));
  assert.equal(response.status, 401);
  const json = await response.json();
  assert.deepEqual(json, { error: 'Invalid or expired session.' });
  assert.ok(!JSON.stringify(json).includes('invalid JWT'));
  assert.equal(mock.requests.length, 1);
});

test('middleware rejects a normal user with 403 and does not call handler', async (t) => {
  const mock = installMock(t);
  let handlerCalled = false;
  const context = makeContext(apiRequest('/api/me', { token: USER_TOKEN }), BASE_ENV);
  context.next = async () => {
    handlerCalled = true;
    return new Response('should not happen');
  };
  const response = await middleware(context);
  assert.equal(response.status, 403);
  assert.deepEqual(await response.json(), { error: 'Admin access required.' });
  assert.equal(handlerCalled, false);
  assert.equal(mock.requests.length, 2);
});

test('middleware rejects an inactive admin with 403', async (t) => {
  installMock(t);
  const response = await callApi(meHandler, apiRequest('/api/me', { token: INACTIVE_ADMIN_TOKEN }));
  assert.equal(response.status, 403);
  assert.deepEqual(await response.json(), { error: 'Admin access required.' });
});

test('middleware returns 503 when profile lookup fails and hides internals', async (t) => {
  const mock = installMock(t);
  mock.historyGetFailure = false;
  const originalFetch = mock.fetch;
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const urlString = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
    if (new URL(urlString).pathname === '/rest/v1/profiles') {
      return jsonResponse({ message: 'relation profiles does not exist', code: '42P01' }, 500);
    }
    return originalFetch(input, init);
  }) as typeof fetch;

  const response = await callApi(meHandler, apiRequest('/api/me'));
  assert.equal(response.status, 503);
  const json = await response.json();
  assert.deepEqual(json, {
    error: 'Authentication service is unavailable.',
    code: 'service_unavailable',
  });
  assert.ok(!JSON.stringify(json).includes('profiles'));
});

test('middleware returns 500 when server configuration is missing', async (t) => {
  const mock = installMock(t);
  const response = await callApi(meHandler, apiRequest('/api/me'), {
    SUPABASE_URL: '',
    SUPABASE_SERVICE_ROLE_KEY: '',
  });
  assert.equal(response.status, 500);
  assert.deepEqual(await response.json(), { error: 'Admin API is not configured.', code: 'config_error' });
  assert.equal(mock.requests.length, 0);
});

/* ------------------------------------------------------------------ */
/* Login / me / logout                                                 */
/* ------------------------------------------------------------------ */

test('GET /api/me returns only whitelisted admin fields', async (t) => {
  installMock(t);
  const response = await callApi(meHandler, apiRequest('/api/me'));
  assert.equal(response.status, 200);
  const json = await response.json();
  assert.deepEqual(json, {
    user: {
      id: ADMIN_ID,
      username: 'admin',
      email: 'admin@portal.local',
      role: 'admin',
      is_active: true,
    },
  });
  assert.ok(!('private_note' in json.user));
});

test('POST /api/login confirms the admin session and rejects other methods', async (t) => {
  installMock(t);
  const response = await callApi(loginHandler, apiRequest('/api/login', { method: 'POST' }));
  assert.equal(response.status, 200);
  const json = await response.json();
  assert.equal(json.user.id, ADMIN_ID);
  assert.equal(json.user.role, 'admin');

  const wrongMethod = await callApi(loginHandler, apiRequest('/api/login', { method: 'GET' }));
  assert.equal(wrongMethod.status, 405);
  assert.equal(wrongMethod.headers.get('allow'), 'POST');
});

test('POST /api/session returns the active admin profile and bypasses the admin-only gate', async (t) => {
  installMock(t);
  const response = await callApi(sessionHandler, apiRequest('/api/session', { method: 'POST' }));
  assert.equal(response.status, 200);
  const json = await response.json();
  assert.equal(json.user.id, ADMIN_ID);
  assert.equal(json.user.role, 'admin');
  assert.ok(!('private_note' in json.user));

  const viaGet = await callApi(sessionHandler, apiRequest('/api/session'));
  assert.equal(viaGet.status, 200);
  assert.equal((await viaGet.json()).user.id, ADMIN_ID);
});

test('POST /api/session returns an active normal user profile for portal handoff', async (t) => {
  installMock(t);
  // callApi routes through the middleware, which must NOT block normal users on /api/session.
  const response = await callApi(sessionHandler, apiRequest('/api/session', { method: 'POST', token: USER_TOKEN }));
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), {
    user: {
      id: USER_ID,
      username: 'user1',
      email: 'user1@portal.local',
      role: 'user',
      is_active: true,
    },
  });
});

test('/api/session rejects inactive accounts, invalid tokens and other methods', async (t) => {
  installMock(t);

  const inactive = await callApi(
    sessionHandler,
    apiRequest('/api/session', { method: 'POST', token: INACTIVE_ADMIN_TOKEN }),
  );
  assert.equal(inactive.status, 403);
  assert.deepEqual(await inactive.json(), {
    error: 'Your account has been deactivated. Please contact an administrator.',
    code: 'account_inactive',
  });

  const invalid = await callApi(
    sessionHandler,
    apiRequest('/api/session', { method: 'POST', token: INVALID_TOKEN }),
  );
  assert.equal(invalid.status, 401);
  assert.deepEqual(await invalid.json(), { error: 'Invalid or expired session.', code: 'invalid_session' });

  const missing = await callApi(sessionHandler, apiRequest('/api/session', { method: 'POST', token: null }));
  assert.equal(missing.status, 401);
  assert.deepEqual(await missing.json(), { error: 'Authentication required.', code: 'authentication_required' });

  const wrongMethod = await callApi(sessionHandler, apiRequest('/api/session', { method: 'DELETE' }));
  assert.equal(wrongMethod.status, 405);
  assert.equal(wrongMethod.headers.get('allow'), 'GET, POST');
});

test('POST /api/session rejects an account whose profile row is missing', async (t) => {
  const mock = installMock(t);
  mock.profiles.delete(USER_ID);
  const response = await callPublic(sessionHandler, apiRequest('/api/session', { method: 'POST', token: USER_TOKEN }));
  assert.equal(response.status, 403);
  assert.deepEqual(await response.json(), {
    error: 'Your account profile is not set up. Please contact an administrator.',
    code: 'profile_missing',
  });
});

test('POST /api/logout revokes the user session with the user token, not the service key', async (t) => {
  const mock = installMock(t);
  const response = await callApi(logoutHandler, apiRequest('/api/logout', { method: 'POST' }));
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), { success: true });

  const logoutCall = mock.requests.find((r) => r.url.pathname === '/auth/v1/logout');
  assert.ok(logoutCall, 'expected Supabase logout call');
  assert.equal(logoutCall.headers.get('authorization'), `Bearer ${ADMIN_TOKEN}`);
  assert.equal(logoutCall.headers.get('apikey'), SERVICE_KEY);
});

/* ------------------------------------------------------------------ */
/* User list / create                                                  */
/* ------------------------------------------------------------------ */

test('GET /api/users lists whitelisted profiles only', async (t) => {
  installMock(t);
  const response = await callApi(usersHandler, apiRequest('/api/users'));
  assert.equal(response.status, 200);
  const json = await response.json();
  assert.equal(json.users.length, 4);
  for (const user of json.users) {
    assert.deepEqual(Object.keys(user).sort(), ['email', 'id', 'is_active', 'role', 'username']);
    assert.ok(!('private_note' in user));
  }
  const admin = json.users.find((u: any) => u.id === ADMIN_ID);
  assert.equal(admin.role, 'admin');
});

test('POST /api/users rejects invalid usernames and weak passwords before calling Supabase', async (t) => {
  const mock = installMock(t);
  const invalidCases: Array<{ body: unknown; expected: RegExp }> = [
    { body: { username: '', password: 'Password1' }, expected: /Username/i },
    { body: { username: 'ab', password: 'Password1' }, expected: /Username/i },
    { body: { username: 'bad user!', password: 'Password1' }, expected: /Username/i },
    { body: { username: 'validuser', password: 'short1' }, expected: /at least 8/i },
    { body: { username: 'validuser', password: 'allletters' }, expected: /letter and one number/i },
    { body: { username: 'validuser', password: '12345678' }, expected: /letter and one number/i },
    { body: { username: 'validuser', password: 'A1' + 'x'.repeat(72) }, expected: /72/i },
    { body: { username: 'validuser' }, expected: /Password/i },
  ];

  for (const testCase of invalidCases) {
    const response = await callApi(
      usersHandler,
      apiRequest('/api/users', { method: 'POST', body: testCase.body }),
    );
    assert.equal(response.status, 400, `expected 400 for ${JSON.stringify(testCase.body)}`);
    const json = await response.json();
    assert.match(json.error, testCase.expected);
  }
  // Only auth/profile verification (GET) calls from middleware; no writes or
  // Auth Admin calls may happen for invalid input.
  assert.equal(
    mock.requests.some(
      (r) =>
        r.url.pathname.startsWith('/auth/v1/admin') ||
        (r.method === 'POST' && r.url.pathname === '/rest/v1/profiles'),
    ),
    false,
    'validation failures must not call Auth Admin or write profiles',
  );

  const invalidJson = await callApi(
    usersHandler,
    apiRequest('/api/users', { method: 'POST', rawBody: '{bad json' }),
  );
  assert.equal(invalidJson.status, 400);
  assert.equal((await invalidJson.json()).error, 'Invalid JSON body.');

  const arrayBody = await callApi(
    usersHandler,
    apiRequest('/api/users', { method: 'POST', body: ['not', 'object'] }),
  );
  assert.equal(arrayBody.status, 400);
});

test('POST /api/users defaults to role=user and ignores smuggled email/is_active', async (t) => {
  const mock = installMock(t);
  const response = await callApi(
    usersHandler,
    apiRequest('/api/users', {
      method: 'POST',
      body: {
        username: '  New User  ',
        password: 'Password1',
        is_active: false,
        email: 'attacker@example.com',
      },
    }),
  );
  assert.equal(response.status, 201);
  const json = await response.json();
  assert.equal(json.user.username, 'new.user');
  assert.equal(json.user.email, 'new.user@portal.local');
  assert.equal(json.user.role, 'user');
  assert.equal(json.user.is_active, true);
  assert.ok(!JSON.stringify(json).includes('Password1'));

  const authCreate = mock.requests.find(
    (r) => r.url.pathname === '/auth/v1/admin/users' && r.method === 'POST',
  );
  assert.ok(authCreate, 'expected Auth Admin create user call');
  assert.deepEqual(authCreate.body, {
    email: 'new.user@portal.local',
    password: 'Password1',
    email_confirm: true,
    user_metadata: { username: 'new.user' },
  });
  assert.equal('role' in authCreate.body, false);
  assert.equal('app_metadata' in authCreate.body, false);
  assert.equal(authCreate.headers.get('authorization'), `Bearer ${SERVICE_KEY}`);

  const profileInsert = mock.requests.find(
    (r) => r.url.pathname === '/rest/v1/profiles' && r.method === 'POST',
  );
  assert.ok(profileInsert, 'expected profile insert');
  assert.equal(profileInsert.url.searchParams.get('on_conflict'), 'id');
  assert.deepEqual(profileInsert.body, {
    id: json.user.id,
    username: 'new.user',
    email: 'new.user@portal.local',
    role: 'user',
    is_active: true,
  });
  assert.equal(mock.profiles.get(json.user.id)?.role, 'user');
});

test('POST /api/users creates an admin account when role=admin and rejects invalid roles', async (t) => {
  const mock = installMock(t);
  const badRole = await callApi(
    usersHandler,
    apiRequest('/api/users', {
      method: 'POST',
      body: { username: 'badrole', password: 'Password1', role: 'superadmin' },
    }),
  );
  assert.equal(badRole.status, 400);
  assert.match((await badRole.json()).error, /Role must be/i);

  const response = await callApi(
    usersHandler,
    apiRequest('/api/users', {
      method: 'POST',
      body: { username: 'secondadmin', password: 'Password1', role: 'admin' },
    }),
  );
  assert.equal(response.status, 201);
  const json = await response.json();
  assert.equal(json.user.username, 'secondadmin');
  assert.equal(json.user.role, 'admin');
  assert.equal(json.user.is_active, true);
  assert.equal(mock.profiles.get(json.user.id)?.role, 'admin');
});

test('DELETE /api/users/:id deletes a normal user and another admin, but blocks self-delete and invalid requests', async (t) => {
  const mock = installMock(t);

  // Self-delete blocked
  const selfRes = await callApi(
    userDeleteHandler,
    apiRequest(`/api/users/${ADMIN_ID}`, { method: 'DELETE' }),
    BASE_ENV,
    { id: ADMIN_ID },
  );
  assert.equal(selfRes.status, 403);
  assert.match((await selfRes.json()).error, /own admin account/i);

  // Invalid UUID -> 400
  const badIdRes = await callApi(
    userDeleteHandler,
    apiRequest('/api/users/not-a-uuid', { method: 'DELETE' }),
    BASE_ENV,
    { id: 'not-a-uuid' },
  );
  assert.equal(badIdRes.status, 400);

  // Wrong method -> 405
  const wrongMethodRes = await callApi(
    userDeleteHandler,
    apiRequest(`/api/users/${USER_ID}`, { method: 'GET' }),
    BASE_ENV,
    { id: USER_ID },
  );
  assert.equal(wrongMethodRes.status, 405);

  // Delete normal user -> 200
  const delUserRes = await callApi(
    userDeleteHandler,
    apiRequest(`/api/users/${USER_ID}`, { method: 'DELETE' }),
    BASE_ENV,
    { id: USER_ID },
  );
  assert.equal(delUserRes.status, 200);
  assert.deepEqual(await delUserRes.json(), { success: true, deleted_id: USER_ID });
  assert.equal(mock.profiles.has(USER_ID), false);
  assert.equal(mock.authUsers.has(USER_ID), false);

  // Deleting already-deleted user -> 404
  const missingRes = await callApi(
    userDeleteHandler,
    apiRequest(`/api/users/${USER_ID}`, { method: 'DELETE' }),
    BASE_ENV,
    { id: USER_ID },
  );
  assert.equal(missingRes.status, 404);

  // Delete another admin when multiple active admins exist -> 200
  const secondAdminId = '66666666-6666-4666-8666-666666666666';
  mock.profiles.set(secondAdminId, {
    id: secondAdminId,
    username: 'admin3',
    email: 'admin3@portal.local',
    role: 'admin',
    is_active: true,
  });
  mock.authUsers.set(secondAdminId, { id: secondAdminId, email: 'admin3@portal.local' });

  const delAdminRes = await callApi(
    userDeleteHandler,
    apiRequest(`/api/users/${secondAdminId}`, { method: 'DELETE' }),
    BASE_ENV,
    { id: secondAdminId },
  );
  assert.equal(delAdminRes.status, 200);
  assert.equal(mock.profiles.has(secondAdminId), false);
  assert.equal(mock.authUsers.has(secondAdminId), false);
});

test('POST /api/users uses configured portal email domain', async (t) => {
  const mock = installMock(t);
  const env = { ...BASE_ENV, PORTAL_EMAIL_DOMAIN: 'staff.example.com' };
  const response = await callApi(
    usersHandler,
    apiRequest('/api/users', { method: 'POST', body: { username: 'DomainUser', password: 'Password1' } }),
    env,
  );
  assert.equal(response.status, 201);
  const json = await response.json();
  assert.equal(json.user.email, 'domainuser@staff.example.com');
  const authCreate = mock.requests.find(
    (r) => r.url.pathname === '/auth/v1/admin/users' && r.method === 'POST',
  );
  assert.equal(authCreate?.body.email, 'domainuser@staff.example.com');
});

test('POST /api/users returns 409 for duplicate username without creating an Auth user', async (t) => {
  const mock = installMock(t);
  const response = await callApi(
    usersHandler,
    apiRequest('/api/users', { method: 'POST', body: { username: 'user1', password: 'Password1' } }),
  );
  assert.equal(response.status, 409);
  assert.match((await response.json()).error, /already exists/i);
  assert.equal(
    mock.requests.some((r) => r.url.pathname === '/auth/v1/admin/users' && r.method === 'POST'),
    false,
  );
  assert.equal(mock.requests.some((r) => r.method === 'POST' && r.url.pathname === '/rest/v1/profiles'), false);
});

test('POST /api/users returns 409 for duplicate email reported by Auth without creating a profile', async (t) => {
  const mock = installMock(t);
  // Profile lookup has no email match, but Auth reports it already exists.
  mock.authUsers.set('55555555-5555-4555-8555-555555555555', {
    id: '55555555-5555-4555-8555-555555555555',
    email: 'orphan@portal.local',
  });

  const response = await callApi(
    usersHandler,
    apiRequest('/api/users', { method: 'POST', body: { username: 'orphan', password: 'Password1' } }),
  );
  assert.equal(response.status, 409);
  assert.match((await response.json()).error, /already exists/i);
  assert.equal(mock.requests.some((r) => r.method === 'POST' && r.url.pathname === '/rest/v1/profiles'), false);
});

test('POST /api/users rolls back the Auth user if profile creation fails', async (t) => {
  const mock = installMock(t);
  mock.profileInsertFailure = true;

  const response = await callApi(
    usersHandler,
    apiRequest('/api/users', { method: 'POST', body: { username: 'rollback', password: 'Password1' } }),
  );
  assert.equal(response.status, 500);
  assert.equal((await response.json()).error, 'Could not create user profile.');

  const createCall = mock.requests.find(
    (r) => r.url.pathname === '/auth/v1/admin/users' && r.method === 'POST',
  );
  assert.ok(createCall);
  const rollbackCall = mock.requests.find(
    (r) => r.url.pathname.startsWith('/auth/v1/admin/users/') && r.method === 'DELETE',
  );
  assert.ok(rollbackCall, 'expected Auth user rollback');
  assert.ok(!Array.from(mock.profiles.values()).some((p) => p.username === 'rollback'));
  assert.equal(mock.authUsers.size, 4, 'failed Auth user should have been deleted');
});

test('POST /api/users maps profile unique violation to 409 and rolls back', async (t) => {
  const mock = installMock(t);
  mock.profileInsertFailure = true;
  mock.profileInsertStatusCode = 409;
  // Mock returns 'insert failed' body for 409 here, so use the Supabase
  // duplicate code override below to exercise the 23505 branch.
  const originalFetch = mock.fetch;
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const response = await originalFetch(input, init);
    if (
      init?.method === 'POST' &&
      String(input).includes('/rest/v1/profiles') &&
      response.status === 409
    ) {
      return jsonResponse({ code: '23505', message: 'duplicate key' }, 409);
    }
    return response;
  }) as typeof fetch;

  const response = await callApi(
    usersHandler,
    apiRequest('/api/users', { method: 'POST', body: { username: 'raceuser', password: 'Password1' } }),
  );
  assert.equal(response.status, 409);
  assert.match((await response.json()).error, /already exists/i);
  assert.ok(
    mock.requests.some((r) => r.url.pathname.startsWith('/auth/v1/admin/users/') && r.method === 'DELETE'),
  );
});

test('POST /api/users returns 502 on Auth create failure without leaking details', async (t) => {
  const mock = installMock(t);
  mock.authCreateFailure = true;
  const response = await callApi(
    usersHandler,
    apiRequest('/api/users', { method: 'POST', body: { username: 'failuser', password: 'Password1' } }),
  );
  assert.equal(response.status, 502);
  assert.deepEqual(await response.json(), { error: 'Could not create user.' });
  assert.equal(mock.requests.some((r) => r.method === 'POST' && r.url.pathname === '/rest/v1/profiles'), false);
});

test('unsupported methods on /api/users return 405', async (t) => {
  installMock(t);
  const response = await callApi(usersHandler, apiRequest('/api/users', { method: 'DELETE' }));
  assert.equal(response.status, 405);
  assert.equal(response.headers.get('allow'), 'GET, POST');
});

/* ------------------------------------------------------------------ */
/* Activate / deactivate                                              */
/* ------------------------------------------------------------------ */

test('PATCH /api/users/:id/active can disable and re-enable a normal user', async (t) => {
  const mock = installMock(t);
  const disable = await callApi(
    activeHandler,
    apiRequest(`/api/users/${USER_ID}/active`, { method: 'PATCH', body: { is_active: false } }),
    BASE_ENV,
    { id: USER_ID },
  );
  assert.equal(disable.status, 200);
  assert.equal((await disable.json()).user.is_active, false);
  assert.equal(mock.profiles.get(USER_ID)?.is_active, false);

  const enable = await callApi(
    activeHandler,
    apiRequest(`/api/users/${SECOND_USER_ID}/active`, { method: 'PATCH', body: { is_active: true } }),
    BASE_ENV,
    { id: SECOND_USER_ID },
  );
  assert.equal(enable.status, 200);
  assert.equal((await enable.json()).user.is_active, true);
  assert.equal(mock.profiles.get(SECOND_USER_ID)?.is_active, true);

  const patchCalls = mock.requests.filter(
    (r) => r.url.pathname === '/rest/v1/profiles' && r.method === 'PATCH',
  );
  assert.equal(patchCalls.length, 2);
  assert.equal(patchCalls[0].headers.get('prefer'), 'return=representation');
});

test('PATCH /api/users/:id/active refuses to modify any admin account', async (t) => {
  const mock = installMock(t);
  for (const adminId of [ADMIN_ID, INACTIVE_ADMIN_ID]) {
    const response = await callApi(
      activeHandler,
      apiRequest(`/api/users/${adminId}/active`, { method: 'PATCH', body: { is_active: false } }),
      BASE_ENV,
      { id: adminId },
    );
    assert.equal(response.status, 403);
    assert.match((await response.json()).error, /admin account cannot/i);
  }
  assert.equal(mock.profiles.get(ADMIN_ID)?.is_active, true);
  assert.equal(mock.profiles.get(INACTIVE_ADMIN_ID)?.is_active, false);
  assert.equal(mock.requests.some((r) => r.method === 'PATCH'), false);
});

test('PATCH /api/users/:id/active validates id, active flag, existence and method', async (t) => {
  const mock = installMock(t);
  const badId = await callApi(
    activeHandler,
    apiRequest('/api/users/not-a-uuid/active', { method: 'PATCH', body: { is_active: false } }),
    BASE_ENV,
    { id: 'not-a-uuid' },
  );
  assert.equal(badId.status, 400);

  const stringFlag = await callApi(
    activeHandler,
    apiRequest(`/api/users/${USER_ID}/active`, { method: 'PATCH', body: { is_active: 'false' } }),
    BASE_ENV,
    { id: USER_ID },
  );
  assert.equal(stringFlag.status, 400);
  assert.match((await stringFlag.json()).error, /true or false/i);

  const missing = await callApi(
    activeHandler,
    apiRequest('/api/users/99999999-9999-4999-8999-999999999999/active', {
      method: 'PATCH',
      body: { is_active: false },
    }),
    BASE_ENV,
    { id: '99999999-9999-4999-8999-999999999999' },
  );
  assert.equal(missing.status, 404);

  const wrongMethod = await callApi(
    activeHandler,
    apiRequest(`/api/users/${USER_ID}/active`, { method: 'POST', body: { is_active: false } }),
    BASE_ENV,
    { id: USER_ID },
  );
  assert.equal(wrongMethod.status, 405);
  assert.equal(mock.requests.some((r) => r.method === 'PATCH'), false);
});

/* ------------------------------------------------------------------ */
/* Reset password                                                     */
/* ------------------------------------------------------------------ */

test('POST /api/users/:id/reset-password updates a normal user password via Auth Admin API', async (t) => {
  const mock = installMock(t);
  const response = await callApi(
    resetPasswordHandler,
    apiRequest(`/api/users/${USER_ID}/reset-password`, {
      method: 'POST',
      body: { password: 'NewPassword9' },
    }),
    BASE_ENV,
    { id: USER_ID },
  );
  assert.equal(response.status, 200);
  const json = await response.json();
  assert.deepEqual(json, { success: true });

  const updateCall = mock.requests.find(
    (r) => r.url.pathname === `/auth/v1/admin/users/${USER_ID}` && r.method === 'PUT',
  );
  assert.ok(updateCall);
  assert.deepEqual(updateCall.body, { password: 'NewPassword9' });
  assert.equal(updateCall.headers.get('authorization'), `Bearer ${SERVICE_KEY}`);
  assert.equal(mock.authUsers.get(USER_ID)?.password, 'NewPassword9');
  assert.ok(!JSON.stringify(json).includes('NewPassword9'));
});

test('POST /api/users/:id/reset-password refuses admin and validates inputs', async (t) => {
  const mock = installMock(t);
  const adminTarget = await callApi(
    resetPasswordHandler,
    apiRequest(`/api/users/${ADMIN_ID}/reset-password`, {
      method: 'POST',
      body: { password: 'NewPassword9' },
    }),
    BASE_ENV,
    { id: ADMIN_ID },
  );
  assert.equal(adminTarget.status, 403);

  for (const password of ['short1', 'lettersonly', '12345678']) {
    const response = await callApi(
      resetPasswordHandler,
      apiRequest(`/api/users/${USER_ID}/reset-password`, { method: 'POST', body: { password } }),
      BASE_ENV,
      { id: USER_ID },
    );
    assert.equal(response.status, 400);
  }

  const badId = await callApi(
    resetPasswordHandler,
    apiRequest('/api/users/bad/reset-password', { method: 'POST', body: { password: 'NewPassword9' } }),
    BASE_ENV,
    { id: 'bad' },
  );
  assert.equal(badId.status, 400);

  const missing = await callApi(
    resetPasswordHandler,
    apiRequest('/api/users/99999999-9999-4999-8999-999999999999/reset-password', {
      method: 'POST',
      body: { password: 'NewPassword9' },
    }),
    BASE_ENV,
    { id: '99999999-9999-4999-8999-999999999999' },
  );
  assert.equal(missing.status, 404);

  const wrongMethod = await callApi(
    resetPasswordHandler,
    apiRequest(`/api/users/${USER_ID}/reset-password`, { method: 'GET' }),
    BASE_ENV,
    { id: USER_ID },
  );
  assert.equal(wrongMethod.status, 405);

  assert.equal(mock.requests.some((r) => r.method === 'PUT'), false);
});

test('POST /api/users/:id/reset-password hides Auth failures', async (t) => {
  const mock = installMock(t);
  mock.resetFailure = true;
  const response = await callApi(
    resetPasswordHandler,
    apiRequest(`/api/users/${USER_ID}/reset-password`, {
      method: 'POST',
      body: { password: 'NewPassword9' },
    }),
    BASE_ENV,
    { id: USER_ID },
  );
  assert.equal(response.status, 502);
  assert.deepEqual(await response.json(), { error: 'Could not reset password.' });
});

/* ------------------------------------------------------------------ */
/* History                                                            */
/* ------------------------------------------------------------------ */

test('GET /api/history filters by category/user, joins usernames, and strips private metadata', async (t) => {
  const mock = installMock(t);
  const response = await callApi(
    historyHandler,
    apiRequest(`/api/history?category=IR&user_id=${USER_ID}`),
  );
  assert.equal(response.status, 200);
  const json = await response.json();
  assert.equal(json.records.length, 1);
  assert.deepEqual(json.records[0], {
    activity_id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
    user_id: USER_ID,
    username: 'user1',
    category: 'IR',
    activity_type: 'Generate',
    input_filename: 'ir_report.xlsx',
    timestamp: '2026-12-30T08:00:00.000Z',
    status: 'Success',
    duration_ms: 1240,
  });

  const historyCall = mock.requests.find((r) => r.url.pathname === '/rest/v1/report_history');
  assert.ok(historyCall);
  assert.equal(historyCall.url.searchParams.get('category'), 'eq.IR');
  assert.equal(historyCall.url.searchParams.get('user_id'), `eq.${USER_ID}`);
  assert.equal(historyCall.url.searchParams.get('limit'), '300');
  assert.equal(historyCall.url.searchParams.get('order'), 'timestamp.desc');
  assert.equal(
    historyCall.url.searchParams.get('select'),
    'activity_id,user_id,category,activity_type,input_filename,timestamp,status,duration_ms',
  );

  const profileCall = mock.requests.find(
    (r) => r.url.pathname === '/rest/v1/profiles' && r.url.searchParams.get('select') === 'id,username',
  );
  assert.ok(profileCall);
  assert.equal(profileCall.url.searchParams.get('id'), `in.(${USER_ID})`);

  const serialized = JSON.stringify(json);
  for (const secret of ['PRIVATE ERROR TEXT', 'device-should-not-leak', 'user-secret-note', 'app_version', 'error_summary', 'device_id']) {
    assert.ok(!serialized.includes(secret), `history response leaked ${secret}`);
  }
});

test('GET /api/history without filters returns all categories and falls back to user_id when username missing', async (t) => {
  installMock(t);
  const response = await callApi(historyHandler, apiRequest('/api/history'));
  assert.equal(response.status, 200);
  const json = await response.json();
  assert.equal(json.records.length, 3);
  const orphan = json.records.find((r: any) => r.user_id === '99999999-9999-4999-8999-999999999999');
  assert.ok(orphan);
  assert.equal('username' in orphan, false);
  assert.equal(orphan.category, 'IR');
  assert.equal(json.records[0].username, 'user1');
  assert.equal(json.records[1].username, 'user2');
});

test('GET /api/history rejects invalid filters, wrong methods, and hides Supabase errors', async (t) => {
  const mock = installMock(t);
  for (const [query, expected] of [
    ['category=Other', /IR or Payment/i],
    ['user_id=not-a-uuid', /Invalid user_id/i],
    ['user_id=eq.1%20or%201=1', /Invalid user_id/i],
  ] as const) {
    const response = await callApi(historyHandler, apiRequest(`/api/history?${query}`));
    assert.equal(response.status, 400);
    assert.match((await response.json()).error, expected);
  }

  const wrongMethod = await callApi(historyHandler, apiRequest('/api/history', { method: 'POST' }));
  assert.equal(wrongMethod.status, 405);
  assert.equal(
    mock.requests.some((r) => r.url.pathname === '/rest/v1/report_history'),
    false,
    'invalid filters/methods must not query report_history',
  );

  mock.historyGetFailure = true;
  const failed = await callApi(historyHandler, apiRequest('/api/history?category=IR'));
  assert.equal(failed.status, 503);
  assert.deepEqual(await failed.json(), { error: 'History service is unavailable.', code: 'service_unavailable' });
});

test('GET /api/history requires an active admin (normal user gets 403)', async (t) => {
  installMock(t);
  const response = await callApi(historyHandler, apiRequest('/api/history', { token: USER_TOKEN }));
  assert.equal(response.status, 403);
});

test('GET /api/history filters by date range and rejects invalid ranges', async (t) => {
  const mock = installMock(t);
  mock.history.push({
    activity_id: 'dddddddd-dddd-4ddd-8ddd-dddddddddddd',
    user_id: USER_ID,
    device_id: 'dev-test',
    category: 'IR',
    activity_type: 'Login',
    input_filename: null,
    timestamp: '2026-12-29T10:00:00.000Z',
    status: 'Success',
    duration_ms: null,
    error_summary: null,
    app_version: '1.4.2',
    created_at: '2026-12-29T10:00:00.000Z',
  });
  const valid = await callApi(
    historyHandler,
    apiRequest('/api/history?category=IR&from=2026-12-01&to=2026-12-30'),
  );
  assert.equal(valid.status, 200);
  const body = await valid.json();
  assert.ok(body.records.some((r: any) => r.activity_type === 'Login'));
  const historyCall = mock.requests.find((r) => r.url.pathname === '/rest/v1/report_history');
  assert.ok(historyCall);
  assert.equal(
    historyCall.url.searchParams.get('and'),
    '(timestamp.gte.2026-12-01T00:00:00.000Z,timestamp.lte.2026-12-30T23:59:59.999Z)',
  );

  for (const query of [
    'from=bad-date',
    'to=2026-13-45',
    'from=2026-12-30&to=2026-12-01',
  ]) {
    const res = await callApi(historyHandler, apiRequest(`/api/history?${query}`));
    assert.equal(res.status, 400, `expected 400 for ${query}`);
  }
});

/* ------------------------------------------------------------------ */
/* Retention cleanup (endpoint + standalone cron worker)              */
/* ------------------------------------------------------------------ */

test('retentionCutoff subtracts exactly 30 days', () => {
  const now = new Date('2026-12-30T12:00:00.000Z');
  assert.equal(retentionCutoff(now), '2026-11-30T12:00:00.000Z');
});

test('POST /cron/retention requires CRON_SECRET, deletes old rows and returns cutoff', async (t) => {
  const mock = installMock(t);
  const envWithoutSecret = { ...BASE_ENV, CRON_SECRET: '' };
  const unconfigured = await callPublic(
    cronHandler,
    new Request('https://admin.example/cron/retention', { method: 'POST' }),
    envWithoutSecret,
  );
  assert.equal(unconfigured.status, 503);

  const noAuth = await callPublic(
    cronHandler,
    new Request('https://admin.example/cron/retention', { method: 'POST' }),
  );
  assert.equal(noAuth.status, 401);

  const wrongSecret = await callPublic(
    cronHandler,
    new Request('https://admin.example/cron/retention', {
      method: 'POST',
      headers: { Authorization: 'Bearer wrong-secret' },
    }),
  );
  assert.equal(wrongSecret.status, 401);

  const wrongMethod = await callPublic(
    cronHandler,
    new Request('https://admin.example/cron/retention', {
      method: 'GET',
      headers: { Authorization: `Bearer ${CRON_SECRET}` },
    }),
  );
  assert.equal(wrongMethod.status, 405);
  assert.equal(mock.requests.length, 0);

  const before = Date.now();
  const response = await callPublic(
    cronHandler,
    new Request('https://admin.example/cron/retention', {
      method: 'POST',
      headers: { Authorization: `Bearer ${CRON_SECRET}` },
    }),
  );
  const after = Date.now();
  assert.equal(response.status, 200);
  const json = await response.json();
  assert.equal(json.success, true);
  assert.equal(typeof json.cutoff, 'string');

  const deleteCall = mock.requests.find(
    (r) => r.url.pathname === '/rest/v1/report_history' && r.method === 'DELETE',
  );
  assert.ok(deleteCall);
  assert.equal(deleteCall.headers.get('prefer'), 'return=minimal');
  assert.equal(deleteCall.headers.get('authorization'), `Bearer ${SERVICE_KEY}`);
  const filter = deleteCall.url.searchParams.get('created_at') || '';
  assert.ok(filter.startsWith('lt.'));
  const cutoffMs = Date.parse(filter.slice(3));
  assert.ok(cutoffMs >= before - 30 * 86400000 - 2000);
  assert.ok(cutoffMs <= after - 30 * 86400000 + 2000);
});

test('POST /cron/retention returns 502 JSON if Supabase delete fails', async (t) => {
  const mock = installMock(t);
  mock.historyDeleteFailure = true;
  const response = await callPublic(
    cronHandler,
    new Request('https://admin.example/cron/retention', {
      method: 'POST',
      headers: { Authorization: `Bearer ${CRON_SECRET}` },
    }),
  );
  assert.equal(response.status, 502);
  assert.deepEqual(await response.json(), { error: 'Retention cleanup failed.', code: 'retention_failed' });
});

test('cron worker scheduled handler runs the shared 30-day cleanup using scheduledTime', async (t) => {
  const mock = installMock(t);
  const scheduledTime = Date.UTC(2026, 11, 30, 3, 0, 0);
  await retentionWorker.scheduled(
    { scheduledTime, cron: '0 3 * * *', noRetry: () => {} },
    BASE_ENV,
    { waitUntil: () => {} },
  );

  const deleteCall = mock.requests.find(
    (r) => r.url.pathname === '/rest/v1/report_history' && r.method === 'DELETE',
  );
  assert.ok(deleteCall);
  assert.equal(
    deleteCall.url.searchParams.get('created_at'),
    'lt.2026-11-30T03:00:00.000Z',
  );
  assert.equal(deleteCall.headers.get('apikey'), SERVICE_KEY);
});

test('cron worker scheduled handler rejects when configuration is missing', async () => {
  await assert.rejects(
    retentionWorker.scheduled(
      { scheduledTime: Date.now(), cron: '0 3 * * *', noRetry: () => {} },
      { SUPABASE_URL: '', SUPABASE_SERVICE_ROLE_KEY: '' },
      { waitUntil: () => {} },
    ),
    /not configured/i,
  );
});
