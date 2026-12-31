# Admin Portal (React + Vite + Cloudflare Pages Functions)

Admin-only panel for the IR & Payment Report Portal:

- Admin login (Supabase Auth email/password; username maps to `username@PORTAL_EMAIL_DOMAIN`)
- Normal user management (create, reset password, enable/disable)
- Separate IR and Payment history dashboards (metadata only, latest 300 records)
- Activity history: user, activity type (Generate / Upload / Download), category
  (IR / Payment), date/time, status, duration, input filename
- Automatic 30-day `report_history` cleanup via a scheduled Cloudflare Worker

The existing Flask portal and report-generation workflows are unchanged.

## Security model

- Browser code uses ONLY `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` (anon key).
- Every `/api/*` request passes through `functions/_middleware.ts`, which:
  1. verifies the `Authorization: Bearer <access_token>` against Supabase Auth,
  2. loads the caller's `profiles` row with the server-side service-role key,
  3. requires `role = 'admin'` and `is_active = true`.
- Admin-only endpoints can never create/modify admin accounts or reset admin passwords.
- History responses only return metadata fields; emails, device IDs, error summaries,
  and other internal columns are not returned.
- Passwords, access tokens, and the service-role key are never logged or returned.
- Cloudflare Pages Functions do not support cron triggers, so the daily cleanup runs
  from the standalone Worker in `admin/cron-worker/`. The same cleanup is also exposed
  as `POST /cron/retention`, protected by `Authorization: Bearer <CRON_SECRET>`.

## Files

- `src/` - React frontend
- `functions/` - Cloudflare Pages Functions (Admin API)
  - `_middleware.ts` - admin gate for `/api/*`
  - `api/login.ts`, `api/me.ts`, `api/logout.ts`
  - `api/users.ts` - list / create normal users
  - `api/users/[id]/active.ts` - enable / disable a normal user
  - `api/users/[id]/reset-password.ts` - reset a normal user's password
  - `api/history.ts` - history metadata, filtered by category and optional user
  - `cron/retention.ts` - protected cleanup endpoint
  - `_lib/` - shared types, HTTP helpers, validation, Supabase REST/Auth helpers, retention
- `cron-worker/` - standalone Worker with daily cron trigger (`0 3 * * *` UTC)
- `tests/admin-api.test.ts` - mocked backend tests (Node test runner)

## Expected Supabase setup (not changed by this code)

- `profiles` table: `id` (matches `auth.users.id`), `username`, `email`, `role`
  (`admin` or `user`), `is_active` (boolean).
- `report_history` table as defined in `../migrations/003_report_history.sql`
  (including `created_at` for 30-day retention).
- One active admin profile. Admin accounts are provisioned manually/externally;
  this panel never creates or edits admin accounts.

Migrations are NOT run by this panel. Do not apply them without reviewing the
existing schema first.

## Local setup

Prerequisites: Node.js and npm. On Windows, use `npm.cmd` if PowerShell blocks
`npm.ps1`.

```powershell
cd admin
npm.cmd install
```

Create local env files from the examples (both are gitignored):

```powershell
Copy-Item .env.example .env
Copy-Item .dev.vars.example .dev.vars
```

- `.env` (browser-safe, Vite):
  - `VITE_SUPABASE_URL` - Supabase project URL
  - `VITE_SUPABASE_ANON_KEY` - Supabase anon/publishable key
  - `VITE_SUPABASE_EMAIL_DOMAIN` - defaults to `portal.local`
  - `VITE_ADMIN_API_URL` - defaults to `/api`
- `.dev.vars` (server-side only, used by `wrangler pages dev` and the cron worker):
  - `SUPABASE_URL`
  - `SUPABASE_SERVICE_ROLE_KEY`
  - `PORTAL_EMAIL_DOMAIN` (default `portal.local`)
  - `CRON_SECRET` (long random value, only needed to call `/cron/retention`)

Do NOT put the service-role key in `.env` or any `VITE_*` variable.

## Run locally

From `admin/` in separate terminals:

1. Build the frontend and run the Pages Functions locally (API at `http://127.0.0.1:8788`):

   ```powershell
   npm.cmd run build
   node node_modules/wrangler/bin/wrangler.js pages dev --port 8788
   ```

   (`npm.cmd run functions:dev` runs the same command.)

2. Start the Vite dev server (proxies `/api` to `http://127.0.0.1:8788`):

   ```powershell
   npm.cmd run dev
   ```

   Open the printed Vite URL (default `http://localhost:5173`).

For a production-like local check, open `http://127.0.0.1:8788/` after building;
Pages dev serves `dist/` and the Functions together.

The Flask portal is still started separately from the repository root with
`py run_server.py`.

## Tests and checks

```powershell
npm.cmd run typecheck
npm.cmd run test:api
npm.cmd run build
node node_modules/wrangler/bin/wrangler.js pages functions build --project-directory . --outdir .wrangler/functions-build-test
```

`test:api` uses Node's built-in test runner and mocks all Supabase HTTP calls;
no real credentials or network access are needed.

## Deploying (only when explicitly approved)

Cloudflare Pages:

- Connect the repository or deploy `admin/dist` with `wrangler pages deploy dist`
  from `admin/`.
- Set `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, and (optionally) `CRON_SECRET`
  as encrypted environment variables/secrets in the Pages project.
- Set the `VITE_*` variables at build time in the Pages build environment.
- `_headers` in `public/` is copied to `dist/` for security headers. SPA deep
  links (`/dashboard`, `/users`) are served from `index.html` by Cloudflare Pages'
  automatic SPA fallback (no `404.html` is shipped).

Scheduled retention Worker (`cron-worker/`):

```powershell
cd admin
node node_modules/wrangler/bin/wrangler.js deploy --config cron-worker/wrangler.toml
```

Before the first deploy, set the Worker secrets (server-side only):

```powershell
node node_modules/wrangler/bin/wrangler.js secret put SUPABASE_URL --config cron-worker/wrangler.toml
node node_modules/wrangler/bin/wrangler.js secret put SUPABASE_SERVICE_ROLE_KEY --config cron-worker/wrangler.toml
```

The cron trigger runs daily at 03:00 UTC and deletes `report_history` rows whose
`created_at` is older than 30 days. A manual run can also be triggered with:

```powershell
node node_modules/wrangler/bin/wrangler.js dev --config cron-worker/wrangler.toml --env-file .dev.vars --test-scheduled
# then open /__scheduled?cron=0+3+*+*+* on the local dev URL
```
