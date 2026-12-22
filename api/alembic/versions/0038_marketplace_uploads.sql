-- WP-23 / F-J06 / REQ-186 / SCR-138: manual Amazon / Walmart CSV uploads. A batch is one
-- committed file of one store; its records keep the normalised rows (the facts themselves go
-- through the raw-first ledger writer). Undo flips the batch to 'undone' and posts compensating
-- facts; rows are never deleted. Settlement deposits never enter sales or profit. Additive only.
CREATE TABLE IF NOT EXISTS ing.upload_batch (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  store_id UUID NOT NULL REFERENCES ws.store(id),
  connector_id UUID NOT NULL,
  report_type TEXT NOT NULL CHECK (report_type IN ('orders','refunds','fees','settlements')),
  file_name TEXT NOT NULL CHECK (length(file_name) BETWEEN 1 AND 200),
  content_hash TEXT NOT NULL,
  row_count INT NOT NULL CHECK (row_count >= 0),
  status TEXT NOT NULL DEFAULT 'committed' CHECK (status IN ('committed','undone')),
  fee_revision INT NOT NULL DEFAULT 0,
  created_by UUID NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  undone_by UUID, undone_at timestamptz,
  FOREIGN KEY (workspace_id, connector_id) REFERENCES ing.connector(workspace_id, id)
);
CREATE INDEX IF NOT EXISTS ix_upload_batch_store
  ON ing.upload_batch (workspace_id, store_id, report_type, status);

CREATE TABLE IF NOT EXISTS ing.upload_record (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  batch_id UUID NOT NULL REFERENCES ing.upload_batch(id),
  row_no INT NOT NULL CHECK (row_no >= 2),
  record_key TEXT NOT NULL,
  payload JSONB NOT NULL,
  raw_payload_id UUID,
  UNIQUE (batch_id, row_no)
);
-- one active key per workspace + store + report type is enforced by the service (status lives
-- on the batch)
CREATE INDEX IF NOT EXISTS ix_upload_record_key ON ing.upload_record (workspace_id, record_key);

CREATE TABLE IF NOT EXISTS ing.settlement (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  store_id UUID NOT NULL REFERENCES ws.store(id),
  batch_id UUID NOT NULL REFERENCES ing.upload_batch(id),
  settlement_id TEXT NOT NULL,
  settled_on DATE NOT NULL,                      -- business day in the store timezone
  deposit NUMERIC(18,4) NOT NULL,
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$')
);
CREATE INDEX IF NOT EXISTS ix_settlement_store ON ing.settlement (workspace_id, store_id);

CREATE TABLE IF NOT EXISTS ing.fee_coverage (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  batch_id UUID NOT NULL REFERENCES ing.upload_batch(id),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  note TEXT NOT NULL CHECK (length(note) BETWEEN 8 AND 1000),
  confirmed_by UUID NOT NULL,
  confirmed_at timestamptz NOT NULL DEFAULT now(),
  fee_revision INT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_fee_coverage_batch ON ing.fee_coverage (batch_id, confirmed_at DESC);

GRANT SELECT, INSERT, UPDATE ON ing.upload_batch TO app_rw;
GRANT SELECT, INSERT ON ing.upload_record, ing.settlement, ing.fee_coverage TO app_rw;
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['ing.upload_batch','ing.upload_record','ing.settlement','ing.fee_coverage'] LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', t);
    IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid = t::regclass
                   AND polname = 'workspace_isolation') THEN
      EXECUTE format('CREATE POLICY workspace_isolation ON %s TO app_rw USING
        (workspace_id = NULLIF(current_setting(''app.workspace_id'', true), '''')::uuid) WITH CHECK
        (workspace_id = NULLIF(current_setting(''app.workspace_id'', true), '''')::uuid)', t);
    END IF;
  END LOOP;
END $$;
