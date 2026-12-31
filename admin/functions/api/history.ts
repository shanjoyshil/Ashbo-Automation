// GET /api/history?category=IR|Payment&user_id=<uuid>
// Returns sanitized report_history metadata across all users (latest 300)
// with usernames joined from profiles. No emails or device IDs are returned.

import { errorResponse, HttpError, json, methodNotAllowed, readJsonSafely } from '../_lib/http.ts';
import { restFetch } from '../_lib/supabase.ts';
import { isValidUuid } from '../_lib/validation.ts';
import type { PagesFunction } from '../_lib/types.ts';

const MAX_RECORDS = 300;
const PROFILE_CHUNK_SIZE = 50;

type HistoryCategory = 'IR' | 'Payment' | 'System';
type ActivityType = 'Generate' | 'Upload' | 'Download' | 'Login' | 'Logout';
type ActivityStatus = 'Success' | 'Failed';

interface HistoryRecord {
  activity_id: string;
  user_id: string;
  username?: string;
  category: HistoryCategory;
  activity_type: ActivityType;
  input_filename: string | null;
  timestamp: string;
  status: ActivityStatus;
  duration_ms: number | null;
}

function isCategory(value: unknown): value is HistoryCategory {
  return value === 'IR' || value === 'Payment' || value === 'System';
}

function isActivityType(value: unknown): value is ActivityType {
  return (
    value === 'Generate' ||
    value === 'Upload' ||
    value === 'Download' ||
    value === 'Login' ||
    value === 'Logout'
  );
}

function isActivityStatus(value: unknown): value is ActivityStatus {
  return value === 'Success' || value === 'Failed';
}

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

function isValidDateParam(value: string): boolean {
  if (!DATE_RE.test(value)) return false;
  const parsed = new Date(`${value}T00:00:00.000Z`);
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().startsWith(value);
}

export const onRequest: PagesFunction = async (context) => {
  if (context.request.method !== 'GET') {
    return methodNotAllowed(['GET']);
  }

  const url = new URL(context.request.url);
  const category = url.searchParams.get('category');
  const userId = url.searchParams.get('user_id');
  const dateFrom = (url.searchParams.get('from') || '').trim();
  const dateTo = (url.searchParams.get('to') || '').trim();

  if (category && !isCategory(category)) {
    return errorResponse(400, 'category must be IR, Payment, or System.');
  }
  if (userId && !isValidUuid(userId)) {
    return errorResponse(400, 'Invalid user_id.');
  }
  if (dateFrom && !isValidDateParam(dateFrom)) {
    return errorResponse(400, 'from must be a valid YYYY-MM-DD date.');
  }
  if (dateTo && !isValidDateParam(dateTo)) {
    return errorResponse(400, 'to must be a valid YYYY-MM-DD date.');
  }
  if (dateFrom && dateTo && dateFrom > dateTo) {
    return errorResponse(400, 'from date cannot be after to date.');
  }

  const query = new URLSearchParams();
  query.set(
    'select',
    'activity_id,user_id,category,activity_type,input_filename,timestamp,status,duration_ms',
  );
  query.set('order', 'timestamp.desc');
  query.set('limit', String(MAX_RECORDS));
  if (category) query.set('category', `eq.${category}`);
  if (userId) query.set('user_id', `eq.${userId}`);
  if (dateFrom && dateTo) {
    query.set('and', `(timestamp.gte.${dateFrom}T00:00:00.000Z,timestamp.lte.${dateTo}T23:59:59.999Z)`);
  } else if (dateFrom) {
    query.set('timestamp', `gte.${dateFrom}T00:00:00.000Z`);
  } else if (dateTo) {
    query.set('timestamp', `lte.${dateTo}T23:59:59.999Z`);
  }

  const res = await restFetch(context.env, `/report_history?${query.toString()}`);
  if (!res.ok) {
    console.error(`History query failed with Supabase status ${res.status}`);
    throw new HttpError(503, 'History service is unavailable.', 'service_unavailable');
  }

  const rawRows = await readJsonSafely(res);
  if (!Array.isArray(rawRows)) {
    throw new HttpError(503, 'History service is unavailable.', 'service_unavailable');
  }

  const rows = rawRows.filter(
    (row): row is Record<string, unknown> =>
      Boolean(row) && typeof row === 'object' && !Array.isArray(row),
  );

  // Look up usernames for the users present in this page of history.
  const userIds = Array.from(
    new Set(
      rows
        .map((row) => row.user_id)
        .filter((id): id is string => typeof id === 'string' && id.length > 0),
    ),
  );
  const usernames = new Map<string, string>();

  for (let i = 0; i < userIds.length; i += PROFILE_CHUNK_SIZE) {
    const chunk = userIds.slice(i, i + PROFILE_CHUNK_SIZE);
    const profileQuery = new URLSearchParams({
      select: 'id,username',
      id: `in.(${chunk.join(',')})`,
    });
    const profileRes = await restFetch(context.env, `/profiles?${profileQuery.toString()}`);
    if (!profileRes.ok) {
      console.error(`History profile lookup failed with Supabase status ${profileRes.status}`);
      throw new HttpError(503, 'History service is unavailable.', 'service_unavailable');
    }
    const profileRows = await readJsonSafely(profileRes);
    if (!Array.isArray(profileRows)) {
      throw new HttpError(503, 'History service is unavailable.', 'service_unavailable');
    }
    for (const profile of profileRows) {
      if (!profile || typeof profile !== 'object' || Array.isArray(profile)) continue;
      const record = profile as Record<string, unknown>;
      if (typeof record.id === 'string' && typeof record.username === 'string') {
        usernames.set(record.id, record.username);
      }
    }
  }

  const records: HistoryRecord[] = [];
  for (const row of rows) {
    if (
      typeof row.activity_id !== 'string' ||
      typeof row.user_id !== 'string' ||
      !isCategory(row.category) ||
      !isActivityType(row.activity_type) ||
      !isActivityStatus(row.status) ||
      typeof row.timestamp !== 'string'
    ) {
      continue;
    }

    const username = usernames.get(row.user_id);
    const record: HistoryRecord = {
      activity_id: row.activity_id,
      user_id: row.user_id,
      category: row.category,
      activity_type: row.activity_type,
      input_filename: typeof row.input_filename === 'string' ? row.input_filename : null,
      timestamp: row.timestamp,
      status: row.status,
      duration_ms: typeof row.duration_ms === 'number' ? row.duration_ms : null,
    };
    if (username) record.username = username;
    records.push(record);
  }

  return json({ records });
};
