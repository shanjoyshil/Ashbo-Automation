# Admin Manual — Ashbo Communication World Admin Portal

## 1. Sign In (Multiple Admins Supported)
- Open the online Admin Portal URL in a browser.
- Sign in with your Admin username/email and password.
- Any active account with `role = 'admin'` in Supabase `profiles` can access the Admin Portal (`admin`, `admin2`, etc.).

## 2. Create a Normal User
1. Go to **User Management**.
2. Enter **Username** (3–32 chars, letters/numbers/`.`/`_`/`-`) and **Temporary password** (min 8 chars, at least 1 letter and 1 number).
3. Click **Create User**.
4. Share the **Username** and **Temporary password** with the user manually.
   - Only normal users (`role = 'user'`) can be created from the web UI.
   - Admin accounts are protected and cannot be created, disabled, or modified from this panel.

## 3. Manage Existing Users
- **Reset Password:** Click **Reset Password** next to the user, enter the new temporary password twice, and click **Update Password**.
- **Disable / Enable:** Click **Disable** to immediately block a user from signing in or using an existing local session (revoked on next profile check). Click **Enable** to restore access.

## 4. View Centralized Activity History
1. Go to **Dashboard**.
2. Choose **IR Dashboard** or **Payment Dashboard**.
3. Filter by **User**, **From** date, and **To** date (click **Clear** to reset).
4. Each row shows **User**, **Activity** (`Generate` / `Upload` / `Download`), **Category** (`IR` / `Payment`), **Filename** (sanitized), **Date/Time**, **Status** (`Success` / `Failed`), and **Duration**.
   - Customer data, MSISDNs, emails, and report contents are **never** uploaded or shown.
   - Records older than **30 days** are automatically removed by the daily cleanup Worker (`03:00 UTC`).
