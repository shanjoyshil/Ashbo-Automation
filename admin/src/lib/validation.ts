// Client-side validation mirrors admin/functions/_lib/validation.ts so the
// admin gets immediate feedback; the server remains authoritative.

export const DEFAULT_EMAIL_DOMAIN = 'portal.local';

const USERNAME_PATTERN = /^[a-z0-9][a-z0-9._-]{1,30}[a-z0-9]$/;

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

export function validatePassword(value: string): string | null {
  if (value.length < 8) return 'Password must be at least 8 characters long.';
  if (value.length > 72) return 'Password must be 72 characters or fewer.';
  if (!/[A-Za-z]/.test(value) || !/\d/.test(value)) {
    return 'Password must include at least one letter and one number.';
  }
  return null;
}
