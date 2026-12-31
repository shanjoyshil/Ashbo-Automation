// Cloudflare Pages Functions middleware.
// Guards every /api/* request: verifies the Supabase access JWT server-side,
// then requires an active profile with role='admin' before calling a handler.
// /api/session is the one exception: it verifies any active account itself so
// the login page can route normal users to the Flask report portal.
// Non-API routes (static assets, /cron/*) pass through untouched.

import { authenticateAdmin } from './_lib/supabase.ts';
import { errorResponse, HttpError } from './_lib/http.ts';
import type { PagesFunction } from './_lib/types.ts';

export const onRequest: PagesFunction = async (context) => {
  const url = new URL(context.request.url);
  if (url.pathname !== '/api' && !url.pathname.startsWith('/api/')) {
    return context.next();
  }

  // Role lookup for the login page; the handler authenticates the caller.
  if (url.pathname === '/api/session') {
    return context.next();
  }

  try {
    const auth = await authenticateAdmin(context.request, context.env);
    if (!auth.ok || !auth.admin) {
      return errorResponse(auth.status || 401, auth.error || 'Authentication required.');
    }

    context.data.admin = auth.admin;
    context.data.accessToken = auth.accessToken;
    return await context.next();
  } catch (error) {
    if (error instanceof HttpError) {
      return errorResponse(error.status, error.message, error.code);
    }
    console.error('Admin API request failed:', error instanceof Error ? error.name : 'unknown error');
    return errorResponse(500, 'Internal server error.');
  }
};
