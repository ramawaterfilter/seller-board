-- WP-04 / F-A03 / REQ-003 + SCR-101 Entity & market: legal entity and brand
-- directories, optional links from each store, and the workspace fiscal year
-- start (F-A04 periods). Additive only, data preserving.
ALTER TABLE ws.workspace ADD COLUMN IF NOT EXISTS fiscal_year_start_month SMALLINT NOT NULL DEFAULT 1;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_workspace_fiscal_year_start_month'
                 AND conrelid='ws.workspace'::regclass) THEN
    ALTER TABLE ws.workspace ADD CONSTRAINT ck_workspace_fiscal_year_start_month
      CHECK (fiscal_year_start_month BETWEEN 1 AND 12);
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS ws.legal_entity (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  country TEXT NOT NULL CHECK (length(country) BETWEEN 1 AND 64),
  active BOOLEAN NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1,
  CONSTRAINT ux_legal_entity_workspace_name UNIQUE (workspace_id, name)
);
CREATE INDEX IF NOT EXISTS ix_legal_entity_workspace ON ws.legal_entity(workspace_id, name);

CREATE TABLE IF NOT EXISTS ws.brand (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  active BOOLEAN NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1,
  CONSTRAINT ux_brand_workspace_name UNIQUE (workspace_id, name)
);
CREATE INDEX IF NOT EXISTS ix_brand_workspace ON ws.brand(workspace_id, name);

-- Stores point at one legal entity and one brand; both stay optional (YAGNI
-- until a consumer exists, links are directory metadata only).
ALTER TABLE ws.store ADD COLUMN IF NOT EXISTS legal_entity_id UUID REFERENCES ws.legal_entity(id);
ALTER TABLE ws.store ADD COLUMN IF NOT EXISTS brand_id UUID REFERENCES ws.brand(id);

GRANT SELECT, INSERT, UPDATE ON ws.legal_entity, ws.brand TO app_rw;
-- No DELETE: directories are evidence; retire rows with active=false instead.

DO $$ DECLARE tbl text; BEGIN
  FOREACH tbl IN ARRAY ARRAY['ws.legal_entity', 'ws.brand'] LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid=tbl::regclass
                   AND polname='workspace_isolation') THEN
      EXECUTE format(
        'CREATE POLICY workspace_isolation ON %s TO app_rw USING
         (workspace_id = NULLIF(current_setting(''app.workspace_id'', true), '''')::uuid)
         WITH CHECK (workspace_id = NULLIF(current_setting(''app.workspace_id'', true), '''')::uuid)',
        tbl);
    END IF;
  END LOOP;
END $$;
