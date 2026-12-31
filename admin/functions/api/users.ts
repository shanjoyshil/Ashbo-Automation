// GET  /api/users  - list profiles
// POST /api/users  - create a user (role='user' or role='admin')

import {
  authAdminFetch,
  normalizeProfile,
  readSupabaseErrorInfo,
  restFetch,
} from '../_lib/supabase.ts';
import {
  errorResponse,
  HttpError,
  json,
  methodNotAllowed,
  readJsonObject,
  readJsonSafely,
} from '../_lib/http.ts';
import {
  getEmailDomain,
  isValidUsername,
  normalizeUsername,
  usernameToEmail,
  validatePassword,
} from '../_lib/validation.ts';
import type { AdminEnv, AdminUser, PagesFunction } from '../_lib/types.ts';

async function profileFieldExists(
  env: AdminEnv,
  field: 'username' | 'email',
  value: string,
): Promise<boolean> {
  const res = await restFetch(
    env,
    `/profiles?select=id&${field}=eq.${encodeURIComponent(value)}&limit=1`,
  );
  if (!res.ok) {
    console.error(`Profile duplicate check failed with Supabase status ${res.status}`);
    throw new HttpError(503, 'User service is unavailable.', 'service_unavailable');
  }
  const rows = await readJsonSafely(res);
  if (!Array.isArray(rows)) {
    throw new HttpError(503, 'User service is unavailable.', 'service_unavailable');
  }
  return rows.length > 0;
}

async function rollbackAuthUser(env: AdminEnv, userId: string): Promise<void> {
  try {
    const res = await authAdminFetch(env, `/admin/users/${encodeURIComponent(userId)}`, {
      method: 'DELETE',
    });
    if (!res.ok) {
      console.error(`Auth user rollback failed with Supabase status ${res.status}`);
    }
  } catch {
    console.error('Auth user rollback failed.');
  }
}

function isDuplicateAuthError(status: number, code: string, message: string): boolean {
  if (status === 409 || status === 422) {
    if (
      code === 'email_exists' ||
      code === 'user_already_exists' ||
      code === '23505' ||
      /already\s+(been\s+)?registered|already\s+exists|duplicate/i.test(message)
    ) {
      return true;
    }
  }
  return false;
}

export const onRequest: PagesFunction = async (context) => {
  const { request, env } = context;

  if (request.method === 'GET') {
    const res = await restFetch(
      env,
      '/profiles?select=id,username,email,role,is_active&order=username.asc',
    );
    if (!res.ok) {
      console.error(`User list failed with Supabase status ${res.status}`);
      throw new HttpError(503, 'User service is unavailable.', 'service_unavailable');
    }
    const rows = await readJsonSafely(res);
    if (!Array.isArray(rows)) {
      throw new HttpError(503, 'User service is unavailable.', 'service_unavailable');
    }
    const users = rows
      .map(normalizeProfile)
      .filter((user): user is AdminUser => user !== null);
    return json({ users });
  }

  if (request.method !== 'POST') {
    return methodNotAllowed(['GET', 'POST']);
  }

  const body = await readJsonObject(request);

  if (typeof body.username !== 'string') {
    return errorResponse(400, 'Username is required.');
  }
  const username = normalizeUsername(body.username);
  if (!isValidUsername(username)) {
    return errorResponse(
      400,
      'Username must be 3-32 characters using letters, numbers, dots, underscores, or hyphens, and must start and end with a letter or number.',
    );
  }

  const passwordCheck = validatePassword(body.password);
  if (!passwordCheck.ok || typeof body.password !== 'string') {
    return errorResponse(400, passwordCheck.error || 'Password is required.');
  }

  let role: 'user' | 'admin' = 'user';
  if (body.role !== undefined && body.role !== null && body.role !== '') {
    if (body.role !== 'user' && body.role !== 'admin') {
      return errorResponse(400, 'Role must be "user" or "admin".');
    }
    role = body.role;
  }

  const email = usernameToEmail(username, getEmailDomain(env.PORTAL_EMAIL_DOMAIN));

  // Friendly duplicate checks before creating an Auth account.
  if (await profileFieldExists(env, 'username', username)) {
    return errorResponse(409, 'A user with this username already exists.');
  }
  if (await profileFieldExists(env, 'email', email)) {
    return errorResponse(409, 'A user with this email already exists.');
  }

  const createRes = await authAdminFetch(env, '/admin/users', {
    method: 'POST',
    body: {
      email,
      password: body.password,
      email_confirm: true,
      user_metadata: { username },
    },
  });

  if (!createRes.ok) {
    const info = await readSupabaseErrorInfo(createRes);
    if (isDuplicateAuthError(info.status, info.code, info.message)) {
      return errorResponse(409, 'A user with this email already exists.');
    }
    console.error(`Auth user creation failed with Supabase status ${createRes.status}`);
    return errorResponse(502, 'Could not create user.');
  }

  const created = await readJsonSafely(createRes);
  let newUserId = '';
  if (created && typeof created === 'object' && !Array.isArray(created)) {
    const record = created as Record<string, unknown>;
    if (typeof record.id === 'string') newUserId = record.id;
    else if (
      record.user &&
      typeof record.user === 'object' &&
      typeof (record.user as Record<string, unknown>).id === 'string'
    ) {
      newUserId = (record.user as Record<string, unknown>).id as string;
    }
  }

  if (!newUserId) {
    console.error('Auth user creation returned no user id.');
    return errorResponse(502, 'Could not create user.');
  }

  // Create the profile with the validated role. Upsert handles projects where
  // an auth.users trigger already created a minimal profile row.
  let profileRes: Response;
  try {
    profileRes = await restFetch(env, '/profiles?on_conflict=id', {
      method: 'POST',
      headers: { Prefer: 'resolution=merge-duplicates,return=representation' },
      body: {
        id: newUserId,
        username,
        email,
        role,
        is_active: true,
      },
    });
  } catch (error) {
    await rollbackAuthUser(env, newUserId);
    throw error;
  }

  if (!profileRes.ok) {
    const info = await readSupabaseErrorInfo(profileRes);
    await rollbackAuthUser(env, newUserId);
    if (info.code === '23505') {
      return errorResponse(409, 'A user with this username or email already exists.');
    }
    console.error(`Profile creation failed with Supabase status ${profileRes.status}`);
    return errorResponse(500, 'Could not create user profile.');
  }

  const profileRows = await readJsonSafely(profileRes);
  const createdProfile = Array.isArray(profileRows)
    ? normalizeProfile(profileRows[0])
    : normalizeProfile(profileRows);

  const user: AdminUser = createdProfile || {
    id: newUserId,
    username,
    email,
    role,
    is_active: true,
  };

  return json({ user }, 201);
};
