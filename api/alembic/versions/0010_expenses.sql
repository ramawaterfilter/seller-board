-- WP-10 / F-D07 / F-D08 / CALC-011 / CALC-024 / CALC-091 (replica M5b): indirect expenses
-- (one-off / recurring / daily-amortized) and variable expense rules (% of sales, per order,
-- per unit, % of ad spend, optionally shown under advertising, CALC-079). Spec §3.2
-- cost.expense, extended with frequency, rate (fraction, §3.1), show_under_advertising,
-- revision and soft delete. Recognition is computed on read (ponytail: cost.expense_schedule
-- and closed-period lineage arrive with period close). Additive.
CREATE TABLE IF NOT EXISTS cost.expense (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  store_id UUID REFERENCES ws.store(id),               -- NULL = all stores (allocated by sales)
  kind TEXT NOT NULL CHECK (kind IN ('indirect','variable')),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  category TEXT CHECK (category IS NULL OR length(category) <= 60),
  amount NUMERIC(18,4) CHECK (amount IS NULL OR amount >= 0),
  currency CHAR(3) CHECK (currency IS NULL OR currency ~ '^[A-Z]{3}$'),
  frequency TEXT CHECK (frequency IN ('one_time','daily','weekly','monthly','monthly_amortized')),
  calc_basis TEXT CHECK (calc_basis IN ('pct_of_sales','per_order','per_unit','pct_ad_spend')),
  rate NUMERIC(9,6) CHECK (rate IS NULL OR (rate >= 0 AND rate <= 1)),
  show_under_advertising BOOLEAN NOT NULL DEFAULT false,
  conditions JSONB NOT NULL DEFAULT '{}'::jsonb,
  starts_on DATE NOT NULL, ends_on DATE,
  created_by UUID,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1, deleted_at timestamptz,
  CHECK (ends_on IS NULL OR ends_on >= starts_on),
  CHECK ((amount IS NULL) = (currency IS NULL)),
  CHECK (kind <> 'indirect' OR (amount IS NOT NULL AND frequency IS NOT NULL AND calc_basis IS NULL
                                AND rate IS NULL AND NOT show_under_advertising)),
  CHECK (kind <> 'variable' OR (calc_basis IS NOT NULL AND frequency IS NULL AND (
          (calc_basis IN ('pct_of_sales','pct_ad_spend') AND rate IS NOT NULL AND amount IS NULL)
       OR (calc_basis IN ('per_order','per_unit') AND amount IS NOT NULL AND rate IS NULL))))
);
CREATE INDEX IF NOT EXISTS ix_expense_ws ON cost.expense (workspace_id, kind, starts_on);

GRANT SELECT, INSERT, UPDATE ON cost.expense TO app_rw;
ALTER TABLE cost.expense ENABLE ROW LEVEL SECURITY;
ALTER TABLE cost.expense FORCE ROW LEVEL SECURITY;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid='cost.expense'::regclass
                 AND polname='workspace_isolation') THEN
    CREATE POLICY workspace_isolation ON cost.expense TO app_rw
      USING (workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid)
      WITH CHECK (workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid);
  END IF;
END $$;
