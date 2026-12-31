// /api/session
// Returns the signed-in user's own profile for any active account (admin or
// normal user). The login page uses it to choose the role-based destination:
// admins continue to the Admin Dashboard, normal users are handed off to the
// Flask report portal. Inactive accounts are rejected here.
//
// This is the only /api route that is not gated by the admin-only middleware;
// it performs the same server-side token + profile verification itself.

import { errorResponse, json, methodNotAllowed } from '../_lib/http.ts';
import { authenticatePortalUser } from '../_lib/supabase.ts';
import type { PagesFunction } from '../_lib/types.ts';

export const onRequest: PagesFunction = async (context) => {
  if (context.request.method !== 'GET' && context.request.method !== 'POST') {
    return methodNotAllowed(['GET', 'POST']);
  }

  const auth = await authenticatePortalUser(context.request, context.env);
  if (!auth.ok || !auth.user) {
    return errorResponse(auth.status || 401, auth.error || 'Authentication required.', auth.code);
  }

  return json({ user: auth.user });
};
