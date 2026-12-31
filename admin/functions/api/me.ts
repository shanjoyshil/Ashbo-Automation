// GET /api/me
// Returns the authenticated active admin profile set by middleware.

import { errorResponse, json, methodNotAllowed } from '../_lib/http.ts';
import type { PagesFunction } from '../_lib/types.ts';

export const onRequest: PagesFunction = async (context) => {
  if (context.request.method !== 'GET') {
    return methodNotAllowed(['GET']);
  }

  const admin = context.data.admin;
  if (!admin) {
    return errorResponse(401, 'Authentication required.');
  }

  return json({ user: admin });
};
