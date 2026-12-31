# Production Deployment & Rollback Guide

Architecture: **Flask Report Portal (local Windows server)** + **React Admin Panel (Cloudflare Pages + Pages Functions)** + **Supabase (Auth + Postgres + RLS)**.

---

## 1. Required Environment Variables

### A. Local Flask Portal (`.env` in repo root — gitignored)
- `SUPABASE_URL` — Supabase project URL
- `SUPABASE_ANON_KEY` — Supabase anon/publishable key (**never** put service-role key here)
- `AUTH_ENABLED=true` — loaded by `run_server.py` (or override via process env)
- `SUPABASE_EMAIL_DOMAIN=portal.local`
- `SESSION_LIFETIME_SECONDS=2592000` (30 days)
- `OFFLINE_LEASE_HOURS=24`
- `AUTH_PROFILE_REVALIDATE_SECONDS=60`
- `CREDENTIAL_MANAGER_TARGET=CreditLimitPortal`
- `ADMIN_PANEL_URL=https://<your-admin-pages-domain>`
- `APP_VERSION=1.4.2`

### B. Cloudflare Pages Build Env (browser-safe `VITE_*`)
- `VITE_SUPABASE_URL`
- `VITE_SUPABASE_ANON_KEY`
- `VITE_SUPABASE_EMAIL_DOMAIN=portal.local`
- `VITE_ADMIN_API_URL=/api`
- `VITE_PORTAL_URL=http://127.0.0.1:5000`

### C. Cloudflare Pages Server Secrets (Dashboard → Settings → Variables and Secrets)
- `SUPABASE_URL`
- `SUPABASE_SERVICE_ROLE_KEY` (**server-side only**)
- `PORTAL_EMAIL_DOMAIN=portal.local`
- `CRON_SECRET` (long random string, optional manual retention trigger)

### D. Retention Cron Worker Secrets (`admin/cron-worker/`)
- `SUPABASE_URL`
- `SUPABASE_SERVICE_ROLE_KEY`

---

## 2. Database Setup (Manual Approval Required)

In **Supabase Dashboard → SQL Editor**:
1. Review and run `migrations/003_report_history.sql` to create `public.report_history` with indexes and INSERT-only RLS (`user_id = auth.uid()`).
2. Confirm `public.profiles` has your active admin accounts (`role = 'admin'`, `is_active = true`).
3. Verify RLS is enabled on `report_history`: normal users can only `INSERT` their own rows; no `SELECT`/`UPDATE`/`DELETE` policies exist for normal users.

---

## 3. Deploy React Admin Panel & Retention Worker (Cloudflare)

```powershell
cd admin
npm.cmd install
npm.cmd run test:api
npm.cmd run build
node node_modules/wrangler/bin/wrangler.js login
node node_modules/wrangler/bin/wrangler.js pages deploy dist
```

Deploy the daily 30-day `report_history` cleanup Worker (`0 3 * * *` UTC):

```powershell
node node_modules/wrangler/bin/wrangler.js deploy --config cron-worker/wrangler.toml
node node_modules/wrangler/bin/wrangler.js secret put SUPABASE_URL --config cron-worker/wrangler.toml
node node_modules/wrangler/bin/wrangler.js secret put SUPABASE_SERVICE_ROLE_KEY --config cron-worker/wrangler.toml
```

---

## 4. Start Local Flask Production Server

1. Stop any older/duplicate Python instances holding port `5000`:
   ```powershell
   .\Stop_Portal.bat
   ```
2. Update `ADMIN_PANEL_URL` in `.env` to your deployed Cloudflare Pages URL.
3. Start the server:
   ```powershell
   .\Start_Portal.bat
   ```
   `run_server.py` enforces exclusive port binding (prevents duplicate instances), enables `AUTH_ENABLED` from `.env`, and starts the background cloud history sync thread (30s interval + immediate wakeup on login/activity).

---

## 5. Health Checks, Logging & Backup

- **Liveness:** `GET /health` → `200 {"status":"ok","data_ready":true,"storage_ready":true}`
- **Readiness:** `GET /ready` → `200 {"status":"ready","db_ready":true,...}`
- **Auth Gate check:** `GET /session-status` → `{"authenticated":false}` (must **not** contain `"reason":"auth_not_enabled"`), and `GET /` → `302` redirect to `/login`.
- **Logs:** `logs/portal_server.log` and `logs/app.log` (sanitized by `SensitiveDataFilter`).
- **Backups:** Back up `data/portal_state.db`, `data/ir_status/`, `data/ir_unbill/`, `data/payment/`, and `.env` (stored securely offline, never committed).

---

## 6. Rollback Procedure

- **Admin Panel:** Cloudflare Pages Dashboard → **Deployments** → select previous working deployment → **Rollback to this deployment**.
- **Local Flask Portal:** Run `.\Stop_Portal.bat`, restore previous application files (keeping `data/` and `.env` intact), and run `.\Start_Portal.bat`.
- **Cron Worker:** Disable or redeploy the previous Worker version in Cloudflare Dashboard; `report_history` rows are never deleted locally.
