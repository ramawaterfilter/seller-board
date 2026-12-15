-- WP-34 (replica M11c): parallel run vs Sellerboard exports (F-B16, REQ-083, CALC-051),
-- spec §3.10. Finance uploads exports downloaded by hand from the Sellerboard UI (no Sellerboard
-- API); the app compares them with its own compat P&L per store-day / store-month and line.
-- Additive only; runs, imports, values and results are evidence (no DELETE grant).

CREATE TABLE IF NOT EXISTS rep.parallel_run (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  store_id UUID NOT NULL REFERENCES ws.store(id),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  starts_on DATE NOT NULL, ends_on DATE NOT NULL CHECK (ends_on >= starts_on),
  settings_profile TEXT NOT NULL DEFAULT 'sellerboard_mirror'
      CHECK (settings_profile IN ('sellerboard_mirror','as_configured')),
  status TEXT NOT NULL DEFAULT 'planned' CHECK (status IN ('planned','running','passed','failed','aborted')),
  exit_criteria JSONB NOT NULL DEFAULT '{}'::jsonb,          -- last evaluation shown on SCR-114
  signed_off_by UUID REFERENCES ws."user"(id), signed_off_at timestamptz,
  created_by UUID NOT NULL REFERENCES ws."user"(id), created_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1,
  CHECK (signed_off_by IS NULL OR signed_off_by <> created_by)   -- second person signs off
);

CREATE TABLE IF NOT EXISTS rep.parallel_run_import (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  parallel_run_id UUID NOT NULL REFERENCES rep.parallel_run(id),
  file_name TEXT NOT NULL CHECK (length(file_name) BETWEEN 1 AND 200),
  file_sha256 TEXT NOT NULL CHECK (file_sha256 ~ '^[0-9a-f]{64}$'),
  export_kind TEXT NOT NULL CHECK (export_kind IN ('dashboard_by_day','dashboard_by_month','dashboard_by_product','orders','pl_table')),
  period_from DATE, period_to DATE, row_count INT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('parsed','rejected')),
  errors JSONB NOT NULL DEFAULT '[]'::jsonb,
  ignored_columns JSONB NOT NULL DEFAULT '[]'::jsonb,       -- headers not recognised (never guessed)
  imported_by UUID REFERENCES ws."user"(id), imported_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (parallel_run_id, file_sha256)
);

CREATE TABLE IF NOT EXISTS rep.parallel_run_value (
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  import_id UUID NOT NULL REFERENCES rep.parallel_run_import(id),
  grain TEXT NOT NULL CHECK (grain IN ('day','month','product_month','order')),
  grain_key TEXT NOT NULL, metric_code TEXT NOT NULL,
  amount NUMERIC(18,4) NOT NULL,
  currency CHAR(3) CHECK (currency IS NULL OR currency ~ '^[A-Z]{3}$'),   -- null for counts
  PRIMARY KEY (import_id, grain, grain_key, metric_code)
);

CREATE TABLE IF NOT EXISTS rep.parallel_run_tolerance (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  metric_code TEXT NOT NULL,
  grain TEXT NOT NULL CHECK (grain IN ('day','month','product_month','order')),
  abs_tolerance NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (abs_tolerance >= 0),
  pct_tolerance NUMERIC(9,6) NOT NULL DEFAULT 0 CHECK (pct_tolerance >= 0 AND pct_tolerance < 1),
  currency CHAR(3) CHECK (currency IS NULL OR currency ~ '^[A-Z]{3}$'),
  updated_by UUID, updated_at timestamptz NOT NULL DEFAULT now(), revision BIGINT NOT NULL DEFAULT 1,
  UNIQUE (workspace_id, metric_code, grain)
);

CREATE TABLE IF NOT EXISTS rep.parallel_run_result (
  id BIGSERIAL PRIMARY KEY,
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  parallel_run_id UUID NOT NULL REFERENCES rep.parallel_run(id),
  grain TEXT NOT NULL, grain_key TEXT NOT NULL, metric_code TEXT NOT NULL,
  ours NUMERIC(18,4), theirs NUMERIC(18,4), diff NUMERIC(18,4), diff_pct NUMERIC(12,6),
  currency CHAR(3),
  within_tolerance BOOLEAN NOT NULL,
  explained_by TEXT CHECK (explained_by IN ('known_config_gap','timing_lag','fx_presentation','data_fix','vendor_defect','other')),
  explanation TEXT CHECK (explanation IS NULL OR length(explanation) <= 500),
  reviewed_by UUID REFERENCES ws."user"(id), reviewed_at timestamptz,
  run_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (parallel_run_id, grain, grain_key, metric_code, run_at)
);
CREATE INDEX IF NOT EXISTS ix_parallel_run_result_latest ON rep.parallel_run_result (parallel_run_id, run_at DESC);

GRANT SELECT, INSERT, UPDATE ON rep.parallel_run, rep.parallel_run_tolerance, rep.parallel_run_result TO app_rw;
GRANT SELECT, INSERT ON rep.parallel_run_import, rep.parallel_run_value TO app_rw;
GRANT USAGE ON SEQUENCE rep.parallel_run_result_id_seq TO app_rw;
DO $$ DECLARE tbl text; BEGIN
  FOREACH tbl IN ARRAY ARRAY['rep.parallel_run','rep.parallel_run_import','rep.parallel_run_value',
                             'rep.parallel_run_tolerance','rep.parallel_run_result'] LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid=tbl::regclass AND polname='workspace_isolation') THEN
      EXECUTE format('CREATE POLICY workspace_isolation ON %s TO app_rw USING
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid) WITH CHECK
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid)', tbl);
    END IF;
  END LOOP;
END $$;
