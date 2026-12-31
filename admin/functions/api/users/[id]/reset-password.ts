// POST /api/users/:id/reset-password
// Set a new temporary password for a normal user via Supabase Auth Admin API.

import { errorResponse, json, methodNotAllowed, readJsonObject } from '../../../_lib/http.ts';
import { authAdminFetch, fetchProfileById } from '../../../_lib/supabase.ts';
import { isValidUuid, validatePassword } from '../../../_lib/validation.ts';
import type { PagesFunction } from '../../../_lib/types.ts';

export const onRequest: PagesFunction = async (context) => {
  if (context.request.method !== 'POST') {
    return methodNotAllowed(['POST']);
  }

  const userId = context.params.id;
  if (!isValidUuid(userId)) {
    return errorResponse(400, 'Invalid user id.');
  }

  const body = await readJsonObject(context.request);
  const passwordCheck = validatePassword(body.password);
  if (!passwordCheck.ok || typeof body.password !== 'string') {
    return errorResponse(400, passwordCheck.error || 'Password is required.');
  }

  const target = await fetchProfileById(context.env, userId);
  if (!target) {
    return errorResponse(404, 'User not found.');
  }
  if (target.role !== 'user' || target.id === context.data.admin?.id) {
    return errorResponse(403, 'Only normal user accounts can have their password reset here.');
  }

  const res = await authAdminFetch(
    context.env,
    `/admin/users/${encodeURIComponent(userId)}`,
    { method: 'PUT', body: { password: body.password } },
  );

  if (!res.ok) {
    if (res.status === 404) {
      return errorResponse(404, 'User account not found.');
    }
    console.error(`Password reset failed with Supabase status ${res.status}`);
    return errorResponse(502, 'Could not reset password.');
  }

  return json({ success: true });
};
