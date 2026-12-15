-- WP-11 / WP-25 (replica M7): report exports (CSV / XLSX / JSON / Claude-ready bundle) with
-- run history, report schedules (spec §3 rep.report_schedule; e-mail stored until a sender
-- exists, signed private links stored as token hashes with expiry), manual cash entries for
-- the cashflow (CALC-073) and the P&L-line -> GL-account map for the journal export
-- (CON-27 file export; QuickBooks / Tally formats are DISC-23). Additive.
CREATE SCHEMA IF NOT EXISTS rep;
GRANT USAGE ON SCHEMA rep TO app_rw;

CREATE TABLE IF NOT EXISTS rep.report_schedule (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  report_code TEXT NOT NULL CHECK (report_code ~ '^[a-z][a-z0-9_]{1,40}$'),
  params JSONB NOT NULL DEFAULT '{}'::jsonb,
  frequency TEXT NOT NULL CHECK (frequency IN ('daily','weekly','monthly')),
  hour SMALLINT NOT NULL DEFAULT 6 CHECK (hour BETWEEN 0 AND 23),
  timezone TEXT NOT NULL,
  format TEXT NOT NULL CHECK (format IN ('csv','xlsx','json','bundle')),
  destination TEXT NOT NULL CHECK (destination IN ('email','signed_link')),
  destination_ref TEXT CHECK (destination_ref IS NULL OR length(destination_ref) <= 320),
  link_token_hash TEXT, link_expires_at timestamptz,
  last_run_at timestamptz, next_run_at timestamptz, enabled BOOLEAN NOT NULL DEFAULT true,
  created_by UUID NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(), revision BIGINT NOT NULL DEFAULT 1,
  deleted_at timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_report_schedule_link ON rep.report_schedule (link_token_hash)
  WHERE link_token_hash IS NOT NULL;

CREATE TABLE IF NOT EXISTS rep.export (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  report_code TEXT NOT NULL,
  params JSONB NOT NULL DEFAULT '{}'::jsonb,
  format TEXT NOT NULL CHECK (format IN ('csv','xlsx','json','bundle')),
  schedule_id UUID REFERENCES rep.report_schedule(id),
  rows INT NOT NULL CHECK (rows >= 0),
  file_name TEXT NOT NULL,
  content_type TEXT NOT NULL,
  content BYTEA NOT NULL CHECK (octet_length(content) <= 20971520),
  sha256 TEXT NOT NULL,
  created_by UUID, created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL                              -- files kept 30 days
);
CREATE INDEX IF NOT EXISTS ix_export_ws ON rep.export (workspace_id, created_at DESC);

CREATE TABLE IF NOT EXISTS rep.cash_entry (                     -- CALC-073 manual items
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  day DATE NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('opening','investment','loan','dividend','other_in','other_out')),
  amount NUMERIC(18,4) NOT NULL CHECK (amount >= 0),
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  note TEXT CHECK (note IS NULL OR length(note) <= 200),
  created_by UUID, created_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1, deleted_at timestamptz
);

CREATE TABLE IF NOT EXISTS rep.gl_account_map (                 -- journal export accounts
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  pnl_line TEXT NOT NULL,
  account TEXT NOT NULL CHECK (length(account) BETWEEN 1 AND 120),
  updated_by UUID, updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1,
  PRIMARY KEY (workspace_id, pnl_line)
);

GRANT SELECT, INSERT, UPDATE ON rep.report_schedule, rep.cash_entry, rep.gl_account_map TO app_rw;
GRANT SELECT, INSERT ON rep.export TO app_rw;
DO $$ DECLARE tbl text; BEGIN
  FOREACH tbl IN ARRAY ARRAY['rep.report_schedule','rep.export','rep.cash_entry','rep.gl_account_map'] LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid=tbl::regclass AND polname='workspace_isolation') THEN
      EXECUTE format('CREATE POLICY workspace_isolation ON %s TO app_rw USING
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid) WITH CHECK
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid)', tbl);
    END IF;
  END LOOP;
END $$;
-- Signed private links: a request that proves possession of the token (its hash in
-- app.link_lookup) may read that one schedule row to learn its workspace; nothing else.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid='rep.report_schedule'::regclass AND polname='link_lookup') THEN
    CREATE POLICY link_lookup ON rep.report_schedule FOR SELECT TO app_rw
      USING (link_token_hash IS NOT NULL
             AND link_token_hash = NULLIF(current_setting('app.link_lookup', true), ''));
  END IF;
END $$;
