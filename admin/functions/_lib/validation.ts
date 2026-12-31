// Input validation shared by Admin API handlers.

export const DEFAULT_EMAIL_DOMAIN = 'portal.local';

const USERNAME_PATTERN = /^[a-z0-9][a-z0-9._-]{1,30}[a-z0-9]$/;
const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function normalizeUsername(value: string): string {
  return value.trim().toLowerCase().replace(/\s+/g, '.');
}

export function getEmailDomain(configured?: string): string {
  const raw = (configured || '').trim().toLowerCase().replace(/^@+/, '');
  if (raw && /^[a-z0-9.-]+$/.test(raw) && raw.includes('.')) return raw;
  return DEFAULT_EMAIL_DOMAIN;
}

export function usernameToEmail(username: string, configuredDomain?: string): string {
  return `${normalizeUsername(username)}@${getEmailDomain(configuredDomain)}`;
}

export function isValidUsername(value: string): boolean {
  return USERNAME_PATTERN.test(value);
}

export interface ValidatedPassword {
  ok: boolean;
  error?: string;
}

export function validatePassword(value: unknown): ValidatedPassword {
  if (typeof value !== 'string') {
    return { ok: false, error: 'Password is required.' };
  }
  if (value.length < 8) {
    return { ok: false, error: 'Password must be at least 8 characters long.' };
  }
  if (value.length > 72) {
    return { ok: false, error: 'Password must be 72 characters or fewer.' };
  }
  if (!/[A-Za-z]/.test(value) || !/\d/.test(value)) {
    return { ok: false, error: 'Password must include at least one letter and one number.' };
  }
  return { ok: true };
}

export function isValidUuid(value: unknown): value is string {
  return typeof value === 'string' && UUID_PATTERN.test(value);
}
