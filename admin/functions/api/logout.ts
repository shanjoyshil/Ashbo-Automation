// POST /api/logout
// Revokes the current Supabase Auth session server-side. The browser also
// clears its local Supabase session, so logout succeeds even if the token
// expired or Supabase is briefly unreachable.

import { errorResponse, json, methodNotAllowed } from '../_lib/http.ts';
import { supabaseFetch } from '../_lib/supabase.ts';
import type { PagesFunction } from '../_lib/types.ts';

export const onRequest: PagesFunction = async (context) => {
  if (context.request.method !== 'POST') {
    return methodNotAllowed(['POST']);
  }

  const accessToken = context.data.accessToken;
  if (!accessToken) {
    return errorResponse(401, 'Authentication required.');
  }

  try {
    // Use scope=local so logging out of the Admin Portal does not revoke
    // separate active sessions (e.g. a user's other browser or local session).
    const res = await supabaseFetch(context.env, '/auth/v1/logout?scope=local', {
      method: 'POST',
      useServiceAuth: false,
      accessToken,
    });
    if (!res.ok && res.status >= 500) {
      console.error(`Supabase logout failed with status ${res.status}`);
    }
  } catch {
    // Best-effort server-side revocation; local client sign-out still runs.
  }

  return json({ success: true });
};
