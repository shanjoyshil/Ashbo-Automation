// POST /cron/retention
// Protected HTTP endpoint that deletes report_history rows older than 30 days.
// Intended for manual/external invocation only. Cloudflare Pages Functions do
// not support scheduled triggers directly; the automatic daily schedule is
// provided by the standalone Worker in admin/cron-worker/.
//
// Auth: Authorization: Bearer <CRON_SECRET> (server-side env only).

import { errorResponse, HttpError, json, methodNotAllowed } from '../_lib/http.ts';
import { runRetention } from '../_lib/retention.ts';
import type { PagesFunction } from '../_lib/types.ts';

function secureEquals(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i += 1) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
}

export const onRequest: PagesFunction = async (context) => {
  if (context.request.method !== 'POST') {
    return methodNotAllowed(['POST']);
  }

  const secret = (context.env.CRON_SECRET || '').trim();
  if (!secret) {
    return errorResponse(503, 'Retention endpoint is not configured.');
  }

  const header = (context.request.headers.get('authorization') || '').trim();
  const match = /^Bearer\s+(\S+)$/i.exec(header);
  if (!match || !secureEquals(match[1], secret)) {
    return errorResponse(401, 'Unauthorized.');
  }

  try {
    const result = await runRetention(context.env, new Date());
    return json({ success: true, cutoff: result.cutoff });
  } catch (error) {
    if (error instanceof HttpError) {
      return errorResponse(error.status, error.message, error.code);
    }
    console.error('Retention endpoint failed:', error instanceof Error ? error.name : 'unknown error');
    return errorResponse(500, 'Internal server error.');
  }
};
