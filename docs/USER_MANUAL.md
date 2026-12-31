# User Manual — Local IR & Payment Report Portal

## 1. First-Time Setup
1. Extract the portable package folder (`Operations_Automation_Portal`) to `Desktop` or `D:\`.
2. Ensure `.env` has the `SUPABASE_URL` and `SUPABASE_ANON_KEY` provided by your Admin (never ask for or store any admin/service key).
3. Double-click **`Start_Portal.bat`**. Your browser opens `http://127.0.0.1:5000/login` automatically.

## 2. Sign In
1. Enter the **Username** and **Password** given to you by your Admin.
2. Keep **Remember me on this device** checked if you want to stay signed in across browser restarts.
3. Click **Sign in**. Normal users are taken straight to the IR & Payment Report Portal.

## 3. Daily Work (All Processing Runs Locally)
- **IR Operations:** IR Unbill, IR Status, IR Evening, Credit Limit, Source Files, Database Hub.
- **Payment Operations:** Upload channel statements, reconcile collections, generate payment batches and Payment Reports.
- All spreadsheets, customer data, and generated reports stay **on your local PC**. Only sanitized activity metadata (action, category, timestamp, status, filename, duration) syncs automatically to the Admin History.
- If your internet drops temporarily, your activity is queued locally and synced automatically once back online.

## 4. Sign Out & Stop Portal
- Click **Logout** in the portal to end your session.
- To close the background server, double-click **`Stop_Portal.bat`**.
- Forgot your password or seeing an account-deactivated message? Contact your Admin to reset or re-enable your account.
