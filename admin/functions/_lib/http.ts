// Small HTTP helpers shared by the Admin API handlers.

const SECURITY_HEADERS: Record<string, string> = {
  'Content-Type': 'application/json; charset=utf-8',
  'Cache-Control': 'no-store',
  'X-Content-Type-Options': 'nosniff',
};

export class HttpError extends Error {
  status: number;
  code?: string;

  constructor(status: number, message: string, code?: string) {
    super(message);
    this.name = 'HttpError';
    this.status = status;
    this.code = code;
  }
}

export function json(data: unknown, status = 200, extraHeaders?: Record<string, string>): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { ...SECURITY_HEADERS, ...(extraHeaders || {}) },
  });
}

export function errorResponse(status: number, message: string, code?: string): Response {
  const body: Record<string, string> = { error: message };
  if (code) body.code = code;
  return json(body, status);
}

export async function readJsonObject(request: Request): Promise<Record<string, unknown>> {
  const declaredLength = Number(request.headers.get('content-length') || '0');
  if (Number.isFinite(declaredLength) && declaredLength > 16384) {
    throw new HttpError(413, 'Request body is too large.');
  }

  let text: string;
  try {
    text = await request.text();
  } catch {
    throw new HttpError(400, 'Could not read request body.');
  }

  if (!text) return {};
  if (text.length > 16384) throw new HttpError(413, 'Request body is too large.');

  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    throw new HttpError(400, 'Invalid JSON body.');
  }

  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new HttpError(400, 'JSON object body required.');
  }
  return parsed as Record<string, unknown>;
}

export async function readJsonSafely(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    return null;
  }
}

export function methodNotAllowed(allowed: string[]): Response {
  return json(
    { error: 'Method not allowed.' },
    405,
    { Allow: allowed.join(', ') },
  );
}
