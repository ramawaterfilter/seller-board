-- WP-07 / CALC-001, CALC-002, CALC-052 (replica M3): tax basis per store, mirroring the
-- spec's ws.marketplace.tax_basis (§3.2). 'inclusive' = charged prices contain output
-- tax (IN GST, UK/EU VAT); 'exclusive' = tax is added on top (US sales tax). Drives the
-- compat Sales line and the CM net-sales split. Additive; existing stores stay inclusive.
ALTER TABLE ws.store ADD COLUMN IF NOT EXISTS tax_basis TEXT NOT NULL DEFAULT 'inclusive';
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_store_tax_basis'
                 AND conrelid='ws.store'::regclass) THEN
    ALTER TABLE ws.store ADD CONSTRAINT ck_store_tax_basis
      CHECK (tax_basis IN ('inclusive','exclusive'));
  END IF;
END $$;
