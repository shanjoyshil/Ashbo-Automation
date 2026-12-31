// Cloudflare Worker cron entry point.
// Runs the shared 30-day report_history retention cleanup using server-side
// Supabase credentials. See admin/functions/_lib/retention.ts.

import { runRetention } from '../../functions/_lib/retention.ts';
import type {
  AdminEnv,
  ExecutionContext,
  ScheduledController,
} from '../../functions/_lib/types.ts';

interface RetentionWorker {
  scheduled(
    controller: ScheduledController,
    env: AdminEnv,
    ctx: ExecutionContext,
  ): Promise<void>;
}

const worker: RetentionWorker = {
  async scheduled(controller, env) {
    const now = new Date(controller.scheduledTime || Date.now());
    const result = await runRetention(env, now);
    console.log(`Scheduled retention cleanup succeeded; cutoff=${result.cutoff}`);
  },
};

export default worker;
