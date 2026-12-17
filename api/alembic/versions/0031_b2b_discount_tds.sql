-- WP-31 owner decisions 2026-12-17 (additive only).
-- 1. F-M01 / REQ-106: a line discount above the price-list tier's max_disc_pct needs a typed
--    reason; it is stored on the document, shown to the checker and audited.
-- 2. REQ-106: price-list CSV imports, idempotent per selling entity x file SHA-256.
-- 3. F-M05 / CALC-098: one TDS certificate per customer x Indian FY quarter (Apr-Jun = Q1). It
--    clears the EXPECTED TDS on that customer's receipts dated in the quarter; the per-receipt
--    b2b.tds_certificate rows of 0030 stay readable (a receipt with one still reads RECEIVED).
--    Rates and thresholds stay settings (⚠ UNVERIFIED until CA sign-off).

ALTER TABLE b2b.invoice ADD COLUMN IF NOT EXISTS discount_reason TEXT
  CHECK (discount_reason IS NULL OR length(discount_reason) BETWEEN 3 AND 300);

CREATE TABLE IF NOT EXISTS b2b.price_list_import (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  legal_entity_id UUID NOT NULL REFERENCES ws.legal_entity(id),
  file_name TEXT NOT NULL, file_sha256 TEXT NOT NULL CHECK (file_sha256 ~ '^[0-9a-f]{64}$'),
  row_count INT NOT NULL, lists_created INT NOT NULL, tiers INT NOT NULL, replaced INT NOT NULL,
  created_by UUID NOT NULL REFERENCES ws."user"(id), created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, legal_entity_id, file_sha256)
);

CREATE TABLE IF NOT EXISTS b2b.tds_quarter_certificate (   -- recorded once, append-only
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  customer_id UUID NOT NULL REFERENCES b2b.customer(id),
  fy TEXT NOT NULL CHECK (fy ~ '^[0-9]{4}-[0-9]{2}$'),
  quarter SMALLINT NOT NULL CHECK (quarter BETWEEN 1 AND 4),
  certificate_no TEXT NOT NULL CHECK (certificate_no ~ '^[A-Za-z0-9/-]{1,40}$'),
  certificate_date DATE NOT NULL,
  amount NUMERIC(18,4) NOT NULL CHECK (amount >= 0), currency CHAR(3) NOT NULL DEFAULT 'INR',
  recorded_by UUID NOT NULL REFERENCES ws."user"(id),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (customer_id, fy, quarter)
);

-- Indian FY quarter of a date: Apr-Jun 1, Jul-Sep 2, Oct-Dec 3, Jan-Mar 4.
CREATE OR REPLACE FUNCTION tax.india_fy_quarter(d DATE) RETURNS SMALLINT LANGUAGE sql IMMUTABLE AS $$
  SELECT (((EXTRACT(MONTH FROM d)::int + 8) % 12) / 3 + 1)::smallint $$;

GRANT EXECUTE ON FUNCTION tax.india_fy_quarter(DATE) TO app_rw;
GRANT SELECT, INSERT ON b2b.price_list_import, b2b.tds_quarter_certificate TO app_rw;
DO $$ DECLARE tbl text; BEGIN
  FOREACH tbl IN ARRAY ARRAY['b2b.price_list_import','b2b.tds_quarter_certificate'] LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid=tbl::regclass AND polname='workspace_isolation') THEN
      EXECUTE format('CREATE POLICY workspace_isolation ON %s TO app_rw USING
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid) WITH CHECK
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid)', tbl);
    END IF;
  END LOOP;
END $$;
