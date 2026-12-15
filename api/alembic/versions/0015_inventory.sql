-- WP-15 (replica M6b): inventory planner data (F-G01..G05, G07, G09, G10, F-C11).
-- Stock is a daily snapshot per warehouse and product as reported by the source (Shopify
-- locations, 3PL / factory files, demo seed); receipts, removals and adjustments are
-- movements; shipped units come from the sales ledger. Shopify / B2B locations map to one
-- physical warehouse so shared stock counts once (CALC-092). Closing a purchase order
-- creates landed-cost COGS batches (CALC-086). Additive.
CREATE SCHEMA IF NOT EXISTS inv;
GRANT USAGE ON SCHEMA inv TO app_rw;

CREATE TABLE IF NOT EXISTS inv.warehouse (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  code TEXT NOT NULL CHECK (code ~ '^[A-Z0-9][A-Z0-9-]{1,39}$'),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  kind TEXT NOT NULL CHECK (kind IN ('factory','3pl','fba','wfs','store','other')),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, code)
);
CREATE TABLE IF NOT EXISTS inv.fulfilment_source (            -- store ships from warehouse
  store_id UUID PRIMARY KEY REFERENCES ws.store(id),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  warehouse_id UUID NOT NULL REFERENCES inv.warehouse(id)
);
CREATE TABLE IF NOT EXISTS inv.location_map (                 -- CALC-092 shared pools
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  source TEXT NOT NULL CHECK (source IN ('shopify_location','b2b_warehouse','fba','wfs','3pl_file')),
  location TEXT NOT NULL CHECK (length(location) BETWEEN 1 AND 120),
  warehouse_id UUID NOT NULL REFERENCES inv.warehouse(id),
  UNIQUE (workspace_id, source, location)
);
CREATE TABLE IF NOT EXISTS inv.stock_snapshot (
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  warehouse_id UUID NOT NULL REFERENCES inv.warehouse(id),
  variant_id UUID NOT NULL REFERENCES cost.product_variant(id),
  day DATE NOT NULL,                                         -- business day, warehouse close
  available INT NOT NULL CHECK (available >= 0),
  reserved INT NOT NULL DEFAULT 0 CHECK (reserved >= 0),
  damaged INT NOT NULL DEFAULT 0 CHECK (damaged >= 0),
  prep INT NOT NULL DEFAULT 0 CHECK (prep >= 0),
  source TEXT NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (warehouse_id, variant_id, day)
);
CREATE INDEX IF NOT EXISTS ix_stock_snapshot_ws ON inv.stock_snapshot (workspace_id, day);
CREATE TABLE IF NOT EXISTS inv.stock_movement (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  warehouse_id UUID NOT NULL REFERENCES inv.warehouse(id),
  variant_id UUID NOT NULL REFERENCES cost.product_variant(id),
  day DATE NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('received','removed','adjust')),
  qty INT NOT NULL CHECK (kind = 'adjust' OR qty > 0),        -- adjust is signed
  reference TEXT, po_line_id UUID,
  created_by UUID, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_stock_movement ON inv.stock_movement (warehouse_id, variant_id, day);

CREATE TABLE IF NOT EXISTS inv.supplier (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  mfg_days INT NOT NULL DEFAULT 0 CHECK (mfg_days BETWEEN 0 AND 365),
  ship_days INT NOT NULL DEFAULT 0 CHECK (ship_days BETWEEN 0 AND 365),
  payment_terms TEXT CHECK (payment_terms IS NULL OR length(payment_terms) <= 120),
  notes TEXT CHECK (notes IS NULL OR length(notes) <= 500),
  created_by UUID, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1, deleted_at timestamptz
);
CREATE TABLE IF NOT EXISTS inv.product_setting (               -- SCR-137
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  variant_id UUID NOT NULL REFERENCES cost.product_variant(id),
  supplier_id UUID REFERENCES inv.supplier(id),
  mfg_days INT NOT NULL DEFAULT 30 CHECK (mfg_days BETWEEN 0 AND 365),
  ship_days INT NOT NULL DEFAULT 10 CHECK (ship_days BETWEEN 0 AND 365),
  buffer_days INT NOT NULL DEFAULT 5 CHECK (buffer_days BETWEEN 0 AND 365),
  target_days INT NOT NULL DEFAULT 60 CHECK (target_days BETWEEN 0 AND 730),
  safety_stock INT NOT NULL DEFAULT 0 CHECK (safety_stock >= 0),
  growth_pct NUMERIC(9,6) NOT NULL DEFAULT 0 CHECK (growth_pct BETWEEN -1 AND 10),
  season NUMERIC(9,6) NOT NULL DEFAULT 1 CHECK (season > 0 AND season <= 10),
  weights NUMERIC(9,6)[] NOT NULL DEFAULT '{0.15,0.15,0.30,0.25,0.15}'
    CHECK (array_length(weights, 1) = 5),
  moq INT CHECK (moq IS NULL OR moq > 0),
  carton INT CHECK (carton IS NULL OR carton > 0),
  pipeline_basis BOOLEAN NOT NULL DEFAULT false,             -- CALC-062 optional basis
  updated_by UUID, updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1,
  UNIQUE (workspace_id, variant_id)
);
CREATE TABLE IF NOT EXISTS inv.purchase_order (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  number TEXT NOT NULL CHECK (length(number) BETWEEN 1 AND 40),
  supplier_id UUID NOT NULL REFERENCES inv.supplier(id),
  warehouse_id UUID NOT NULL REFERENCES inv.warehouse(id),
  status TEXT NOT NULL DEFAULT 'draft'
    CHECK (status IN ('draft','ordered','shipped','received','closed','cancelled')),
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  freight NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (freight >= 0),
  ordered_on DATE, expected_on DATE, shipped_on DATE, closed_on DATE,
  notes TEXT CHECK (notes IS NULL OR length(notes) <= 500),
  created_by UUID, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1,
  UNIQUE (workspace_id, number)
);
CREATE TABLE IF NOT EXISTS inv.purchase_order_line (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  purchase_order_id UUID NOT NULL REFERENCES inv.purchase_order(id),
  variant_id UUID NOT NULL REFERENCES cost.product_variant(id),
  qty INT NOT NULL CHECK (qty > 0),
  unit_price NUMERIC(18,4) NOT NULL CHECK (unit_price >= 0),
  shipped_qty INT NOT NULL DEFAULT 0 CHECK (shipped_qty >= 0),
  received_qty INT NOT NULL DEFAULT 0 CHECK (received_qty >= 0),
  cost_batch_id UUID REFERENCES cost.cost_batch(id),
  UNIQUE (purchase_order_id, variant_id)
);

GRANT SELECT, INSERT, UPDATE ON inv.warehouse, inv.fulfilment_source, inv.location_map,
  inv.supplier, inv.product_setting, inv.purchase_order, inv.purchase_order_line TO app_rw;
GRANT SELECT, INSERT ON inv.stock_snapshot, inv.stock_movement TO app_rw;
DO $$ DECLARE tbl text; BEGIN
  FOREACH tbl IN ARRAY ARRAY['inv.warehouse','inv.fulfilment_source','inv.location_map',
    'inv.stock_snapshot','inv.stock_movement','inv.supplier','inv.product_setting',
    'inv.purchase_order','inv.purchase_order_line'] LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid=tbl::regclass AND polname='workspace_isolation') THEN
      EXECUTE format('CREATE POLICY workspace_isolation ON %s TO app_rw USING
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid) WITH CHECK
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid)', tbl);
    END IF;
  END LOOP;
END $$;
