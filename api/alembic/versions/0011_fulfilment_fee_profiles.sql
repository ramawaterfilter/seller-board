-- WP-13 / WP-35 (replica M5c): shipping and pick & pack profiles (F-D04/F-D05, CALC-020/021),
-- payment-fee rules per gateway (F-D06/F-D13, CALC-022) and the per-store mixed-order
-- shipping policy (spec ws.store.fbm_shipping_policy: sum | highest). Estimates computed on
-- read; an actual always replaces its estimate (CALC-105). Additive.
ALTER TABLE ws.store ADD COLUMN IF NOT EXISTS shipping_policy TEXT NOT NULL DEFAULT 'sum';
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_store_shipping_policy'
                 AND conrelid='ws.store'::regclass) THEN
    ALTER TABLE ws.store ADD CONSTRAINT ck_store_shipping_policy CHECK (shipping_policy IN ('sum','highest'));
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS cost.fulfilment_profile (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  store_id UUID REFERENCES ws.store(id),                 -- NULL = all stores
  variant_id UUID REFERENCES cost.product_variant(id),   -- shipping only; NULL = all products
  kind TEXT NOT NULL CHECK (kind IN ('shipping','pick_pack')),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  cost_per_unit NUMERIC(18,4) CHECK (cost_per_unit IS NULL OR cost_per_unit >= 0),
  per_order NUMERIC(18,4) CHECK (per_order IS NULL OR per_order >= 0),
  per_item NUMERIC(18,4) CHECK (per_item IS NULL OR per_item >= 0),
  first_x INT CHECK (first_x IS NULL OR first_x >= 1),
  first_x_rate NUMERIC(18,4) CHECK (first_x_rate IS NULL OR first_x_rate >= 0),
  starts_on DATE NOT NULL, ends_on DATE,
  created_by UUID,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1, deleted_at timestamptz,
  CHECK (ends_on IS NULL OR ends_on >= starts_on),
  CHECK (kind <> 'shipping' OR (cost_per_unit IS NOT NULL AND per_order IS NULL AND per_item IS NULL
                                AND first_x IS NULL AND first_x_rate IS NULL)),
  CHECK (kind <> 'pick_pack' OR (cost_per_unit IS NULL AND variant_id IS NULL AND per_order IS NOT NULL
                                 AND per_item IS NOT NULL AND (first_x IS NULL) = (first_x_rate IS NULL)))
);
CREATE INDEX IF NOT EXISTS ix_fulfilment_profile_ws ON cost.fulfilment_profile (workspace_id, kind, starts_on);

CREATE TABLE IF NOT EXISTS cost.payment_fee_rule (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  store_id UUID REFERENCES ws.store(id),
  payment_method TEXT NOT NULL DEFAULT 'any' CHECK (payment_method IN ('any','prepaid','cod')),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  mode TEXT NOT NULL DEFAULT 'rule' CHECK (mode IN ('rule','auto')),   -- auto = actual fee only
  platform_pct NUMERIC(9,6) NOT NULL DEFAULT 0 CHECK (platform_pct >= 0 AND platform_pct <= 1),
  gateway_pct NUMERIC(9,6) NOT NULL DEFAULT 0 CHECK (gateway_pct >= 0 AND gateway_pct <= 1),
  fixed_fee NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (fixed_fee >= 0),
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  starts_on DATE NOT NULL, ends_on DATE,
  created_by UUID,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1, deleted_at timestamptz,
  CHECK (ends_on IS NULL OR ends_on >= starts_on)
);

GRANT SELECT, INSERT, UPDATE ON cost.fulfilment_profile, cost.payment_fee_rule TO app_rw;
DO $$ DECLARE tbl text; BEGIN
  FOREACH tbl IN ARRAY ARRAY['cost.fulfilment_profile','cost.payment_fee_rule'] LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid=tbl::regclass AND polname='workspace_isolation') THEN
      EXECUTE format('CREATE POLICY workspace_isolation ON %s TO app_rw USING
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid) WITH CHECK
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid)', tbl);
    END IF;
  END LOOP;
END $$;
