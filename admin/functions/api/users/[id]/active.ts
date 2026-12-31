// PATCH /api/users/:id/active
// Enable or disable a normal user. The admin account can never be changed.

import { errorResponse, json, methodNotAllowed, readJsonObject, readJsonSafely } from '../../../_lib/http.ts';
import { fetchProfileById, normalizeProfile, restFetch } from '../../../_lib/supabase.ts';
import { isValidUuid } from '../../../_lib/validation.ts';
import type { PagesFunction } from '../../../_lib/types.ts';

export const onRequest: PagesFunction = async (context) => {
  if (context.request.method !== 'PATCH') {
    return methodNotAllowed(['PATCH']);
  }

  const userId = context.params.id;
  if (!isValidUuid(userId)) {
    return errorResponse(400, 'Invalid user id.');
  }

  const body = await readJsonObject(context.request);
  if (typeof body.is_active !== 'boolean') {
    return errorResponse(400, 'is_active must be true or false.');
  }
  const isActive = body.is_active;

  const target = await fetchProfileById(context.env, userId);
  if (!target) {
    return errorResponse(404, 'User not found.');
  }
  if (target.role !== 'user' || target.id === context.data.admin?.id) {
    return errorResponse(403, 'The admin account cannot be disabled or modified here.');
  }

  const res = await restFetch(
    context.env,
    `/profiles?id=eq.${encodeURIComponent(userId)}`,
    {
      method: 'PATCH',
      headers: { Prefer: 'return=representation' },
      body: { is_active: isActive },
    },
  );

  if (!res.ok) {
    console.error(`User status update failed with Supabase status ${res.status}`);
    return errorResponse(503, 'User service is unavailable.');
  }

  const rows = await readJsonSafely(res);
  const updated = Array.isArray(rows) ? normalizeProfile(rows[0]) : normalizeProfile(rows);
  if (!updated) {
    return errorResponse(404, 'User not found.');
  }

  return json({ user: updated });
};
