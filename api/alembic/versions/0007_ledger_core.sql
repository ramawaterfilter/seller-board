-- WP-06 / WP-07 / WP-37 (replica M2): channel reference data, manual FX rates, product
-- and COGS batch master, normalized ledger (orders, lines, refunds, fee taxonomy, fee
-- events, revisions) and spend-only ad tables. DDL follows engineering spec §3.2/§3.13.
-- Deviations: workspace_id added to child tables (order_line, product_variant) so row
-- security covers them; currency_rate gains an optional workspace_id for manually
-- entered workspace rates (NULL = shared reference rate). Additive only.
CREATE SCHEMA IF NOT EXISTS cost;
CREATE SCHEMA IF NOT EXISTS ledger;
CREATE SCHEMA IF NOT EXISTS ads;

-- Channel dimension (rule 13), reference data seeded here.
CREATE TABLE IF NOT EXISTS ws.channel (
  code TEXT PRIMARY KEY CHECK (code ~ '^[a-z][a-z0-9_]{1,30}$'),
  name TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('marketplace','d2c','b2b','other')),
  is_manual BOOLEAN NOT NULL DEFAULT false,
  display_order INT NOT NULL DEFAULT 100,
  active BOOLEAN NOT NULL DEFAULT true
);
INSERT INTO ws.channel(code,name,kind,is_manual,display_order,active) VALUES
  ('amazon','Amazon','marketplace',false,10,true),
  ('shopify','Shopify','d2c',false,20,true),
  ('b2b','B2B','b2b',true,30,true),
  ('walmart','Walmart','marketplace',false,40,false),
  ('ebay','eBay','marketplace',false,50,false),
  ('tiktok_shop','TikTok Shop','marketplace',false,60,false),
  ('other','Other','other',false,90,true)
ON CONFLICT (code) DO NOTHING;

CREATE TABLE IF NOT EXISTS ws.currency_rate (
  id BIGSERIAL PRIMARY KEY,
  workspace_id UUID REFERENCES ws.workspace(id),
  base CHAR(3) NOT NULL CHECK (base ~ '^[A-Z]{3}$'),
  quote CHAR(3) NOT NULL CHECK (quote ~ '^[A-Z]{3}$'),
  rate_date DATE NOT NULL,
  rate NUMERIC(20,10) NOT NULL CHECK (rate > 0),
  source TEXT NOT NULL CHECK (source IN ('RBI','ECB','manual','settlement_implied')),
  raw_payload_id UUID,
  created_by UUID,
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (base <> quote)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_currency_rate
  ON ws.currency_rate (workspace_id, base, quote, rate_date, source) NULLS NOT DISTINCT;
CREATE INDEX IF NOT EXISTS ix_currency_rate_lookup ON ws.currency_rate (base, quote, rate_date DESC);

-- Product master and COGS batches (spec §3.2 costing).
CREATE TABLE IF NOT EXISTS cost.product (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  brand_id UUID REFERENCES ws.brand(id),
  internal_sku TEXT NOT NULL CHECK (length(internal_sku) BETWEEN 1 AND 120),
  title TEXT NOT NULL,
  tags TEXT[] NOT NULL DEFAULT '{}',
  is_bundle BOOLEAN NOT NULL DEFAULT false,
  hidden BOOLEAN NOT NULL DEFAULT false,
  cogs_method TEXT NOT NULL DEFAULT 'period' CHECK (cogs_method IN ('period','weighted_average','fifo')),
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1, deleted_at timestamptz,
  UNIQUE (workspace_id, internal_sku)
);
CREATE TABLE IF NOT EXISTS cost.product_variant (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  product_id UUID NOT NULL REFERENCES cost.product(id),
  variant_sku TEXT NOT NULL,
  attributes JSONB NOT NULL DEFAULT '{}'::jsonb,
  weight_g INT, length_mm INT, width_mm INT, height_mm INT,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1, deleted_at timestamptz,
  UNIQUE (product_id, variant_sku)
);
CREATE TABLE IF NOT EXISTS cost.sku_map (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  store_id UUID NOT NULL REFERENCES ws.store(id),
  variant_id UUID NOT NULL REFERENCES cost.product_variant(id),
  channel_sku TEXT NOT NULL,
  asin TEXT, fnsku TEXT, shopify_variant_gid TEXT, walmart_item_id TEXT, ean TEXT, upc TEXT,
  matched_by TEXT CHECK (matched_by IN ('shopify_variant_id','asin','sku','ean','upc','manual')),
  condition TEXT NOT NULL DEFAULT 'new',
  valid_from DATE NOT NULL DEFAULT '1970-01-01', valid_to DATE,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1,
  UNIQUE (store_id, channel_sku, valid_from)
);
CREATE TABLE IF NOT EXISTS cost.cost_batch (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  variant_id UUID NOT NULL REFERENCES cost.product_variant(id),
  store_id UUID REFERENCES ws.store(id),
  method TEXT NOT NULL CHECK (method IN ('period','weighted_average','fifo')),
  receipt_date DATE NOT NULL,
  period_end DATE,
  units_received NUMERIC(14,4),
  units_remaining NUMERIC(14,4),
  unit_cost NUMERIC(18,4) NOT NULL CHECK (unit_cost >= 0),
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  comment TEXT, source TEXT NOT NULL DEFAULT 'manual',
  purchase_order_id UUID,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1, deleted_at timestamptz,
  CHECK (period_end IS NULL OR period_end >= receipt_date)
);
CREATE INDEX IF NOT EXISTS ix_cost_batch_lookup ON cost.cost_batch (variant_id, store_id, receipt_date);

-- Normalized ledger (spec §3.2, §4). Revisions are append-only.
CREATE TABLE IF NOT EXISTS ledger.revision (
  id BIGSERIAL PRIMARY KEY,
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  entity_type TEXT NOT NULL,
  entity_id UUID NOT NULL,
  revision_no INT NOT NULL CHECK (revision_no > 0),
  cause TEXT NOT NULL CHECK (cause IN ('ingest','webhook','backfill','replay','restatement','manual_edit','normalizer_upgrade','retention')),
  raw_payload_id UUID,
  diff JSONB,
  effective_ts timestamptz NOT NULL DEFAULT now(),
  actor UUID,
  supersedes_revision_id BIGINT REFERENCES ledger.revision(id),
  UNIQUE (entity_type, entity_id, revision_no)
);
CREATE INDEX IF NOT EXISTS ix_revision_entity ON ledger.revision (entity_type, entity_id, revision_no DESC);

CREATE TABLE IF NOT EXISTS ledger.order_header (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  store_id UUID NOT NULL REFERENCES ws.store(id),
  external_order_id TEXT NOT NULL,
  channel TEXT NOT NULL REFERENCES ws.channel(code),
  legal_entity_id UUID NOT NULL REFERENCES ws.legal_entity(id),
  sales_channel_detail TEXT,
  is_business_order BOOLEAN NOT NULL DEFAULT false,
  external_reference TEXT,
  payment_method TEXT CHECK (payment_method IN ('prepaid','cod','unknown')),
  fulfillment_channel TEXT CHECK (fulfillment_channel IN ('FBA','FBM','MCF','WFS','SHOPIFY','3PL','B2B')),
  is_multichannel BOOLEAN NOT NULL DEFAULT false,
  linked_order_id UUID REFERENCES ledger.order_header(id),
  status TEXT NOT NULL,
  order_ts timestamptz NOT NULL,
  processed_ts timestamptz,
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  presentment_currency CHAR(3),
  order_total NUMERIC(18,4), subtotal NUMERIC(18,4), tax_total NUMERIC(18,4),
  shipping_total NUMERIC(18,4), discount_total NUMERIC(18,4),
  customer_id UUID,
  ship_country CHAR(2), ship_region TEXT,
  ship_region_source TEXT NOT NULL DEFAULT 'unknown' CHECK (ship_region_source IN
      ('shopify_address','b2b_place_of_supply','amazon_region_report','amazon_rdt','unknown')),
  raw_payload_id UUID NOT NULL,
  revision_id BIGINT NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (store_id, external_order_id)
);
CREATE INDEX IF NOT EXISTS ix_order_header_ts ON ledger.order_header (store_id, order_ts);
CREATE INDEX IF NOT EXISTS ix_order_header_customer ON ledger.order_header (customer_id);
CREATE INDEX IF NOT EXISTS ix_order_header_channel ON ledger.order_header (workspace_id, legal_entity_id, channel, order_ts);
CREATE INDEX IF NOT EXISTS ix_order_header_extref ON ledger.order_header (workspace_id, external_reference)
  WHERE external_reference IS NOT NULL;

CREATE TABLE IF NOT EXISTS ledger.order_line (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  order_id UUID NOT NULL REFERENCES ledger.order_header(id),
  external_line_id TEXT NOT NULL,
  channel_sku TEXT NOT NULL, asin TEXT,
  variant_id UUID REFERENCES cost.product_variant(id),
  qty_ordered INT NOT NULL CHECK (qty_ordered >= 0), qty_shipped INT NOT NULL DEFAULT 0,
  item_price NUMERIC(18,4) NOT NULL, item_tax NUMERIC(18,4) NOT NULL DEFAULT 0,
  promo_discount NUMERIC(18,4) NOT NULL DEFAULT 0,
  shipping_price NUMERIC(18,4) NOT NULL DEFAULT 0, shipping_tax NUMERIC(18,4) NOT NULL DEFAULT 0,
  giftwrap_price NUMERIC(18,4) NOT NULL DEFAULT 0,
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  revision_id BIGINT NOT NULL,
  UNIQUE (order_id, external_line_id)
);
CREATE INDEX IF NOT EXISTS ix_order_line_variant ON ledger.order_line (variant_id);

CREATE TABLE IF NOT EXISTS ledger.refund_event (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  store_id UUID NOT NULL REFERENCES ws.store(id),
  order_id UUID REFERENCES ledger.order_header(id), order_line_id UUID REFERENCES ledger.order_line(id),
  external_refund_id TEXT,
  posted_ts timestamptz NOT NULL,
  qty INT NOT NULL DEFAULT 0,
  refunded_amount NUMERIC(18,4) NOT NULL,
  refunded_tax NUMERIC(18,4) NOT NULL DEFAULT 0,
  refunded_shipping NUMERIC(18,4) NOT NULL DEFAULT 0,
  fee_reversal NUMERIC(18,4) NOT NULL DEFAULT 0,
  refund_admin_fee NUMERIC(18,4) NOT NULL DEFAULT 0,
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  reason TEXT,
  return_condition TEXT CHECK (return_condition IN ('SELLABLE','UNSELLABLE','PENDING','UNKNOWN')),
  is_deferred BOOLEAN NOT NULL DEFAULT false,
  raw_payload_id UUID NOT NULL, revision_id BIGINT NOT NULL,
  UNIQUE (store_id, external_refund_id, order_line_id)
);
CREATE INDEX IF NOT EXISTS ix_refund_event_ts ON ledger.refund_event (store_id, posted_ts);

-- Every observed fee code is registered; unknown codes land in 'unclassified' (GV-011).
CREATE TABLE IF NOT EXISTS ledger.fee_taxonomy (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  channel TEXT NOT NULL REFERENCES ws.channel(code),
  fee_code TEXT NOT NULL,
  pnl_line TEXT NOT NULL,
  is_inbound BOOLEAN NOT NULL DEFAULT false,
  amortize_daily BOOLEAN NOT NULL DEFAULT false,
  includes_gst BOOLEAN NOT NULL DEFAULT false,
  first_seen_at timestamptz NOT NULL DEFAULT now(), classified_at timestamptz, classified_by UUID,
  UNIQUE (workspace_id, channel, fee_code)
);

CREATE TABLE IF NOT EXISTS ledger.fee_event (
  id UUID NOT NULL DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL, store_id UUID NOT NULL,
  order_id UUID, order_line_id UUID, settlement_id UUID,
  external_event_id TEXT,
  event_group TEXT NOT NULL,
  fee_code TEXT NOT NULL,
  taxonomy_id UUID,
  posted_ts timestamptz NOT NULL,
  amount NUMERIC(18,4) NOT NULL,
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  tax_amount NUMERIC(18,4),
  asin TEXT, channel_sku TEXT, variant_id UUID,
  raw_json JSONB NOT NULL,
  raw_payload_id UUID NOT NULL, revision_id BIGINT NOT NULL,
  PRIMARY KEY (id, posted_ts)
) PARTITION BY RANGE (posted_ts);
CREATE TABLE IF NOT EXISTS ledger.fee_event_default PARTITION OF ledger.fee_event DEFAULT;
CREATE INDEX IF NOT EXISTS ix_fee_event_store_ts ON ledger.fee_event (store_id, posted_ts);
CREATE INDEX IF NOT EXISTS ix_fee_event_tax ON ledger.fee_event (taxonomy_id);
CREATE INDEX IF NOT EXISTS ix_fee_event_settlement ON ledger.fee_event (settlement_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_fee_event_ext
  ON ledger.fee_event (store_id, external_event_id, fee_code, posted_ts) WHERE external_event_id IS NOT NULL;

-- Ad spend only (spec §3.13; marketing omitted v0.3). Spend in account currency.
CREATE TABLE IF NOT EXISTS ads.ad_account (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  connector_id UUID NOT NULL REFERENCES ing.connector(id),
  platform TEXT NOT NULL CHECK (platform IN ('amazon_ads','google_ads','meta_ads','walmart_connect','tiktok_ads','csv_other')),
  spend_source TEXT NOT NULL DEFAULT 'connector' CHECK (spend_source IN ('connector','settlement')),
  external_account_id TEXT NOT NULL,
  legal_entity_id UUID NOT NULL REFERENCES ws.legal_entity(id),
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  timezone TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','paused','revoked')),
  revision BIGINT NOT NULL DEFAULT 1,
  UNIQUE (workspace_id, platform, external_account_id)
);
CREATE TABLE IF NOT EXISTS ads.ad_spend_day (
  workspace_id UUID NOT NULL, store_id UUID NOT NULL, day DATE NOT NULL,
  ad_account_id UUID NOT NULL REFERENCES ads.ad_account(id),
  platform TEXT NOT NULL,
  level TEXT NOT NULL CHECK (level IN ('account','campaign','advertised_product')),
  ad_entity_id UUID, product_master_id UUID,
  spend NUMERIC(18,4) NOT NULL CHECK (spend >= 0),
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  source TEXT NOT NULL CHECK (source IN ('api','csv_upload')),
  restated_at timestamptz,
  status TEXT NOT NULL DEFAULT 'fresh' CHECK (status IN ('fresh','stale','incomplete')),
  built_from_revision_id BIGINT NOT NULL, built_at timestamptz NOT NULL DEFAULT now()
) PARTITION BY RANGE (day);
CREATE TABLE IF NOT EXISTS ads.ad_spend_day_default PARTITION OF ads.ad_spend_day DEFAULT;
CREATE UNIQUE INDEX IF NOT EXISTS ux_ad_spend_day ON ads.ad_spend_day
  (store_id, day, ad_account_id, level, ad_entity_id, product_master_id) NULLS NOT DISTINCT;

-- Grants: no DELETE anywhere; revisions, fee events and refund events are append-only.
GRANT USAGE ON SCHEMA cost, ledger, ads TO app_rw;
GRANT SELECT ON ws.channel TO app_rw;
GRANT SELECT, INSERT ON ws.currency_rate TO app_rw;
GRANT USAGE ON SEQUENCE ws.currency_rate_id_seq, ledger.revision_id_seq TO app_rw;
GRANT SELECT, INSERT, UPDATE ON cost.product, cost.product_variant, cost.sku_map, cost.cost_batch TO app_rw;
GRANT SELECT, INSERT, UPDATE ON ledger.order_header, ledger.order_line, ledger.fee_taxonomy TO app_rw;
GRANT SELECT, INSERT ON ledger.revision, ledger.refund_event, ledger.fee_event TO app_rw;
GRANT SELECT, INSERT, UPDATE ON ads.ad_account, ads.ad_spend_day TO app_rw;

DO $$ DECLARE tbl text; BEGIN
  FOREACH tbl IN ARRAY ARRAY['cost.product','cost.product_variant','cost.sku_map','cost.cost_batch',
      'ledger.revision','ledger.order_header','ledger.order_line','ledger.refund_event',
      'ledger.fee_taxonomy','ledger.fee_event','ledger.fee_event_default',
      'ads.ad_account','ads.ad_spend_day','ads.ad_spend_day_default'] LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid=tbl::regclass AND polname='workspace_isolation') THEN
      EXECUTE format('CREATE POLICY workspace_isolation ON %s TO app_rw USING
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid) WITH CHECK
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid)', tbl);
    END IF;
  END LOOP;
  -- Shared reference rates (workspace_id NULL) are readable by every workspace; only
  -- workspace rates can be written by the application.
  ALTER TABLE ws.currency_rate ENABLE ROW LEVEL SECURITY;
  ALTER TABLE ws.currency_rate FORCE ROW LEVEL SECURITY;
  IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid='ws.currency_rate'::regclass AND polname='rate_read') THEN
    CREATE POLICY rate_read ON ws.currency_rate FOR SELECT TO app_rw USING
      (workspace_id IS NULL OR workspace_id=NULLIF(current_setting('app.workspace_id',true),'')::uuid);
    CREATE POLICY rate_insert ON ws.currency_rate FOR INSERT TO app_rw WITH CHECK
      (workspace_id=NULLIF(current_setting('app.workspace_id',true),'')::uuid);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='revision_no_change' AND tgrelid='ledger.revision'::regclass) THEN
    CREATE TRIGGER revision_no_change BEFORE UPDATE OR DELETE ON ledger.revision
      FOR EACH ROW EXECUTE FUNCTION platform.reject_audit_mutation();
    CREATE TRIGGER fee_event_no_change BEFORE UPDATE OR DELETE ON ledger.fee_event
      FOR EACH ROW EXECUTE FUNCTION platform.reject_audit_mutation();
    CREATE TRIGGER refund_event_no_change BEFORE UPDATE OR DELETE ON ledger.refund_event
      FOR EACH ROW EXECUTE FUNCTION platform.reject_audit_mutation();
  END IF;
END $$;
