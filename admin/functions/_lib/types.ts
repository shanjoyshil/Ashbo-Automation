// Shared server-side types for the Admin API (Cloudflare Pages Functions).

export type UserRole = 'admin' | 'user';

export interface AdminUser {
  id: string;
  username: string;
  email: string;
  role: UserRole;
  is_active: boolean;
}

export interface R2ObjectBody {
  body: ReadableStream | null;
  size: number;
  httpEtag?: string;
}

export interface R2Bucket {
  get(key: string): Promise<R2ObjectBody | null>;
}

export interface AdminEnv {
  SUPABASE_URL?: string;
  SUPABASE_SERVICE_ROLE_KEY?: string;
  PORTAL_EMAIL_DOMAIN?: string;
  PORTAL_DOWNLOAD_URL?: string;
  CRON_SECRET?: string;
  PORTAL_BUCKET?: R2Bucket;
}

export interface AdminRequestData {
  admin?: AdminUser;
  accessToken?: string;
  [key: string]: unknown;
}

export interface PagesContext<E = AdminEnv, D = AdminRequestData> {
  request: Request;
  env: E;
  params: Record<string, string | string[]>;
  data: D;
  next: () => Promise<Response>;
  waitUntil: (promise: Promise<unknown>) => void;
}

export type PagesFunction<E = AdminEnv, D = AdminRequestData> = (
  context: PagesContext<E, D>,
) => Response | Promise<Response>;

export interface ScheduledController {
  scheduledTime: number;
  cron: string;
  noRetry: () => void;
}

export interface ExecutionContext {
  waitUntil: (promise: Promise<unknown>) => void;
  passThroughOnException?: () => void;
}
