# Operations Automation Portal

Local desktop web portal and cloud Admin Panel for **Robi Credit Operations (International Roaming)**.

## Architecture Overview

| Component | Location | Description |
|-----------|----------|-------------|
| **Local Web Portal (Flask + Waitress)** | `web/`, `core/`, `run_server.py` | Runs locally (`http://127.0.0.1:5000`) with User ID + Password authentication (`AUTH_ENABLED=true`), local SQLite WAL job/history store, and background cloud history sync (`cloud_sync.py`). |
| **Automation Processes** | `processes/` | `credit_limit`, `ir_evening`, `ir_status`, `ir_unbill`, and `payment` (collections, breakdown, gateway settlement, payment report & Rules Studio). |
| **Outlook Integration** | `infrastructure/outlook/` | Windows Outlook COM reader (requires Outlook Desktop + `pywin32` on Windows). |
| **Cloud Admin Portal** | `admin/` | React + TypeScript + Vite + Cloudflare Pages Functions backed by Supabase. Supports multiple admins, full activity history viewing, creating users & admins, password reset, enable/disable, and permanent account deletion. |

## Quick Start (Local Portal)

1. Copy `.env.example` to `.env` and fill in your Supabase URL, anon key, `AUTH_ENABLED=true`, and `ADMIN_PANEL_URL`.
2. Start the local portal:

```powershell
# Using the Windows launcher (prefers bundled python_runtime if present)
.\Start_Portal.bat

# Or directly via Waitress
py run_server.py
```

3. Open `http://127.0.0.1:5000` in your browser and sign in with your User ID and password.
4. To stop the server: run `.\Stop_Portal.bat` or press `Ctrl+C` in the server terminal.

> **LAN access (optional):** By default the portal binds to `127.0.0.1` only. Pass `--lan` (`py run_server.py --lan`) to bind to `0.0.0.0` and allow office LAN clients.

## Quick Start (Admin Panel)

```powershell
cd admin
npm install
npm run build
npm run test:api
```

- Local preview with Cloudflare Pages Functions: `npm run functions:dev` (configure `admin/.dev.vars` from `admin/.dev.vars.example`).
- Deploy `admin/dist` + `admin/functions` to Cloudflare Pages with `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, and `CRON_SECRET` set in Cloudflare Secrets.

## Other Entry Points

- **CLI Mode**: `py main.py`
- **Background Service**: `py background_service.py --once` or `py background_service.py --interval 30`
- **Quality Gate**: `py scripts/quality_gate.py`
