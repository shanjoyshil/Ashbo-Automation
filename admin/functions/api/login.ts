// POST /api/login
// The browser signs in with Supabase Auth first (anon key), then calls this
// endpoint with the resulting access token. Middleware verifies the JWT and
// the active-admin profile before this handler returns the admin session.

import { errorResponse, json, methodNotAllowed } from '../_lib/http.ts';
import type { PagesFunction } from '../_lib/types.ts';

export const onRequest: PagesFunction = async (context) => {
  if (context.request.method !== 'POST') {
    return methodNotAllowed(['POST']);
  }

  const admin = context.data.admin;
  if (!admin) {
    return errorResponse(401, 'Authentication required.');
  }

  return json({ user: admin });
};
