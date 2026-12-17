-- WP-09 merge a duplicate product into the real product (owner request 2026-12-17; REQ-024,
-- REQ-085; CALC-087 one COGS master shared across identifiers; REQ-174 closed months frozen).
-- Read-time mapping: ledger rows keep their variant; every profit read that groups or costs by
-- order / refund line variant uses cost.effective_variant(). effective_from is set by the
-- service to the first day after the latest closed month of the stores the duplicate sold in,
-- so closed months never change. No chains (service-checked). Additive only.
CREATE TABLE IF NOT EXISTS cost.variant_merge (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  from_variant_id UUID NOT NULL REFERENCES cost.product_variant(id),
  to_variant_id UUID NOT NULL REFERENCES cost.product_variant(id),
  effective_from DATE NOT NULL,
  created_by UUID,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1, deleted_at timestamptz,
  CHECK (from_variant_id <> to_variant_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_variant_merge_from ON cost.variant_merge (from_variant_id)
  WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS ix_variant_merge_to ON cost.variant_merge (to_variant_id)
  WHERE deleted_at IS NULL;

GRANT SELECT, INSERT, UPDATE ON cost.variant_merge TO app_rw;
ALTER TABLE cost.variant_merge ENABLE ROW LEVEL SECURITY;
ALTER TABLE cost.variant_merge FORCE ROW LEVEL SECURITY;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid = 'cost.variant_merge'::regclass
                 AND polname = 'workspace_isolation') THEN
    CREATE POLICY workspace_isolation ON cost.variant_merge TO app_rw USING
      (workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid) WITH CHECK
      (workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid);
  END IF;
END $$;

-- The variant a line counts under: its live merge target when the line's store-local day is on
-- or after the merge's effective_from, else its own variant (NULL stays NULL).
CREATE OR REPLACE FUNCTION cost.effective_variant(p_ws uuid, p_variant uuid, p_day date)
RETURNS uuid LANGUAGE sql STABLE AS $$
  SELECT coalesce((SELECT m.to_variant_id FROM cost.variant_merge m
                   WHERE m.workspace_id = p_ws AND m.from_variant_id = p_variant
                     AND m.deleted_at IS NULL AND p_day >= m.effective_from), p_variant)
$$;
GRANT EXECUTE ON FUNCTION cost.effective_variant(uuid, uuid, date) TO app_rw;
