// GET /api/download-portal
// Authenticated download endpoint for Operations_Automation_Portal.zip.
// Guarded by functions/_middleware.ts (requires an active admin session).
// Uses free external HTTPS link (PORTAL_DOWNLOAD_URL, e.g. Google Drive / GitHub Releases)
// so no paid/card-gated Cloudflare R2 bucket is required.

import { errorResponse, json, methodNotAllowed } from '../_lib/http.ts';
import type { PagesFunction } from '../_lib/types.ts';

export const onRequest: PagesFunction = async (context) => {
  if (context.request.method !== 'GET') {
    return methodNotAllowed(['GET']);
  }

  const rawUrl = (context.env.PORTAL_DOWNLOAD_URL || '').trim();
  if (!rawUrl) {
    return errorResponse(
      503,
      'Portal download link is not configured yet. Set PORTAL_DOWNLOAD_URL in Cloudflare Pages Variables.',
      'download_not_configured',
    );
  }

  let parsed: URL;
  try {
    parsed = new URL(rawUrl);
  } catch {
    return errorResponse(500, 'Configured portal download link is invalid.', 'invalid_download_url');
  }
  if (parsed.protocol !== 'https:') {
    return errorResponse(500, 'Portal download link must use HTTPS.', 'invalid_download_url');
  }

  return json({ url: parsed.toString() });
};
