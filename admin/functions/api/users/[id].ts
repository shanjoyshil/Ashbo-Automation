// DELETE /api/users/:id
// Permanently delete a user or another admin (Auth user + profiles row).
// Guards against deleting the currently signed-in admin or the last active admin.

import { errorResponse, HttpError, json, methodNotAllowed, readJsonSafely } from '../../_lib/http.ts';
import { authAdminFetch, fetchProfileById, restFetch } from '../../_lib/supabase.ts';
import { isValidUuid } from '../../_lib/validation.ts';
import type { PagesFunction } from '../../_lib/types.ts';

export const onRequest: PagesFunction = async (context) => {
  if (context.request.method !== 'DELETE') {
    return methodNotAllowed(['DELETE']);
  }

  const userId = context.params.id;
  if (!isValidUuid(userId)) {
    return errorResponse(400, 'Invalid user id.');
  }

  if (userId === context.data.admin?.id) {
    return errorResponse(403, 'You cannot delete your own admin account.');
  }

  const target = await fetchProfileById(context.env, userId);
  if (!target) {
    return errorResponse(404, 'User not found.');
  }

  if (target.role === 'admin' && target.is_active) {
    const activeAdminsRes = await restFetch(
      context.env,
      '/profiles?select=id&role=eq.admin&is_active=eq.true',
    );
    if (!activeAdminsRes.ok) {
      console.error(`Active admin count failed with Supabase status ${activeAdminsRes.status}`);
      throw new HttpError(503, 'User service is unavailable.', 'service_unavailable');
    }
    const activeAdmins = await readJsonSafely(activeAdminsRes);
    if (!Array.isArray(activeAdmins) || activeAdmins.length <= 1) {
      return errorResponse(403, 'Cannot delete the last active admin account.');
    }
  }

  const authDeleteRes = await authAdminFetch(
    context.env,
    `/admin/users/${encodeURIComponent(userId)}`,
    { method: 'DELETE' },
  );

  if (!authDeleteRes.ok && authDeleteRes.status !== 404) {
    console.error(`Auth user deletion failed with Supabase status ${authDeleteRes.status}`);
    return errorResponse(502, 'Could not delete user.');
  }

  // Ensure the profile row is removed even if the database does not cascade deletes.
  const profileDeleteRes = await restFetch(
    context.env,
    `/profiles?id=eq.${encodeURIComponent(userId)}`,
    { method: 'DELETE' },
  );
  if (!profileDeleteRes.ok && profileDeleteRes.status !== 404) {
    console.error(`Profile deletion failed with Supabase status ${profileDeleteRes.status}`);
    return errorResponse(503, 'User account was removed from Auth, but profile cleanup failed.');
  }

  return json({ success: true, deleted_id: userId });
};
