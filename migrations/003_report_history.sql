-- Phase 2: Report History table migration
-- Run this in the Supabase SQL Editor.
-- Safe to re-run: uses DO blocks for idempotent policy creation.
-- This table stores metadata only (no customer data, no report contents).
--
-- Note: gen_random_uuid() is provided by pgcrypto extension which is
-- automatically available in Supabase. No CREATE EXTENSION needed.

CREATE TABLE IF NOT EXISTS public.report_history (
    activity_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES auth.users(id),
    device_id TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('IR', 'Payment')),
    activity_type TEXT NOT NULL CHECK (activity_type IN ('Generate', 'Upload', 'Download', 'Login', 'Logout')),
    input_filename TEXT,
    timestamp TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('Success', 'Failed')),
    duration_ms INTEGER,
    error_summary TEXT,
    app_version TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- IMPORTANT: CREATE TABLE IF NOT EXISTS does not upgrade an existing table.
-- If an older report_history schema already exists (different columns,
-- constraints, or types), this SQL will not alter it. Existing installations
-- with an older report_history schema require a reviewed manual migration
-- (e.g. ALTER TABLE ... ADD COLUMN / DROP COLUMN / ALTER TYPE) before applying
-- this file, to ensure the columns and CHECK constraints above are present.
-- Do not execute this migration blindly against an existing table.

-- Indexes for common query patterns
CREATE INDEX IF NOT EXISTS idx_report_history_user ON public.report_history(user_id);
CREATE INDEX IF NOT EXISTS idx_report_history_created_at ON public.report_history(created_at);
CREATE INDEX IF NOT EXISTS idx_report_history_category ON public.report_history(category);
CREATE INDEX IF NOT EXISTS idx_report_history_activity_type ON public.report_history(activity_type);
CREATE INDEX IF NOT EXISTS idx_report_history_status ON public.report_history(status);

-- Row Level Security
ALTER TABLE public.report_history ENABLE ROW LEVEL SECURITY;

-- Normal users can insert only their own records (user_id must match auth.uid())
-- No SELECT, UPDATE, or DELETE policies for normal users.
DO $$
BEGIN
    DROP POLICY IF EXISTS report_history_insert_own ON public.report_history;
    CREATE POLICY report_history_insert_own
    ON public.report_history FOR INSERT
    TO authenticated
    WITH CHECK (user_id = auth.uid());
END $$;

-- Admin (service-role key, server-side) bypasses RLS for all operations
-- No explicit policy needed; service_role bypasses RLS.

-- Notes:
-- - user_id is NOT NULL: unattended/local-only records (user_id=NULL) are never synced to cloud.
-- - activity_id is UUID: prevents duplicates on retry (INSERT ON CONFLICT DO NOTHING).
-- - error_summary is sanitized on the client before sync (no MSISDNs, emails, customer names).
-- - input_filename is sanitized on the client before sync (secure_filename + pattern redaction).
-- - Normal users can ONLY INSERT their own records. No SELECT, UPDATE, or DELETE.
-- - Admin (service-role) has full access server-side.
-- - output_file_name is NOT stored in cloud - local-only.
