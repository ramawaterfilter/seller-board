-- WP-07 / F-D01 / REQ-030 / SCR-032 (replica M5a): fee-code classification is edited with
-- optimistic concurrency, and P&L lines come from a fixed list (unknown codes stay
-- 'unclassified' and in totals, GV-011). Additive.
ALTER TABLE ledger.fee_taxonomy ADD COLUMN IF NOT EXISTS revision BIGINT NOT NULL DEFAULT 1;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_fee_taxonomy_pnl_line'
                 AND conrelid='ledger.fee_taxonomy'::regclass) THEN
    ALTER TABLE ledger.fee_taxonomy ADD CONSTRAINT ck_fee_taxonomy_pnl_line CHECK (pnl_line IN
      ('payment_fee','marketplace_fee','shipping','refund_admin','tax_withheld','other','unclassified'));
  END IF;
END $$;
