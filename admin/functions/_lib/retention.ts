// 30-day retention cleanup for cloud report_history metadata.
// Shared by the protected /cron/retention Pages Function endpoint and the
// standalone Cloudflare Worker cron trigger (cron-worker/).

import { HttpError } from './http.ts';
import { restFetch } from './supabase.ts';
import type { AdminEnv } from './types.ts';

export const RETENTION_DAYS = 30;

export function retentionCutoff(now: Date = new Date()): string {
  return new Date(now.getTime() - RETENTION_DAYS * 24 * 60 * 60 * 1000).toISOString();
}

export async function runRetention(
  env: AdminEnv,
  now: Date = new Date(),
): Promise<{ cutoff: string }> {
  const cutoff = retentionCutoff(now);
  const res = await restFetch(
    env,
    `/report_history?created_at=lt.${encodeURIComponent(cutoff)}`,
    {
      method: 'DELETE',
      headers: { Prefer: 'return=minimal' },
    },
  );

  if (!res.ok) {
    console.error(`Retention cleanup failed with Supabase status ${res.status}`);
    throw new HttpError(502, 'Retention cleanup failed.', 'retention_failed');
  }

  console.log(`Retention cleanup completed for report_history rows older than ${cutoff}`);
  return { cutoff };
}
