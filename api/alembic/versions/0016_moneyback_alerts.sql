-- WP-16 / WP-17 (replica M6c): Money Back candidates and claims (spec §3 mb), alert rules
-- and alerts with dedup (CALC-043). Candidates come from the own data (warehouse
-- reconciliation, refunds without a received return, courier weight disputes); claims are
-- manual records (no provider call); credits are recorded per claim (CALC-044). Alerts are
-- in-app; e-mail routing is stored but not sent until a sender is configured. Additive.
CREATE SCHEMA IF NOT EXISTS mb;
CREATE SCHEMA IF NOT EXISTS alert;
GRANT USAGE ON SCHEMA mb, alert TO app_rw;

CREATE TABLE IF NOT EXISTS mb.reimbursement_candidate (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  store_id UUID REFERENCES ws.store(id),
  warehouse_id UUID REFERENCES inv.warehouse(id),
  candidate_type TEXT NOT NULL CHECK (candidate_type IN ('lost','damaged','return_not_received',
    'refund_without_return','fee_overcharge_weight','fee_overcharge_dimension','other')),
  source_key TEXT NOT NULL,                                  -- stable identity of the finding
  counterparty TEXT,                                         -- 3PL, courier, marketplace
  claimable BOOLEAN NOT NULL DEFAULT true,                   -- false = internal write-off
  variant_id UUID REFERENCES cost.product_variant(id),
  order_external_id TEXT, reference TEXT,
  event_day DATE NOT NULL, eligibility_deadline DATE,
  qty INT, unit_cost NUMERIC(18,4), estimated_amount NUMERIC(18,4), currency CHAR(3)
    CHECK (currency IS NULL OR currency ~ '^[A-Z]{3}$'),
  status TEXT NOT NULL DEFAULT 'open'
    CHECK (status IN ('open','claimed','ignored','expired','auto_reimbursed')),
  detected_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1,
  CHECK (estimated_amount IS NULL OR currency IS NOT NULL),
  UNIQUE (workspace_id, source_key)
);

CREATE TABLE IF NOT EXISTS mb.claim (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  candidate_id UUID NOT NULL REFERENCES mb.reimbursement_candidate(id),
  case_reference TEXT CHECK (case_reference IS NULL OR length(case_reference) <= 120),
  policy_version TEXT CHECK (policy_version IS NULL OR length(policy_version) <= 120),
  evidence_note TEXT CHECK (evidence_note IS NULL OR length(evidence_note) <= 1000),
  appeal_note TEXT CHECK (appeal_note IS NULL OR length(appeal_note) <= 1000),
  deadline DATE,
  filed_on DATE NOT NULL, filed_by UUID,
  claimed_amount NUMERIC(18,4) NOT NULL CHECK (claimed_amount >= 0),
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  status TEXT NOT NULL DEFAULT 'filed'
    CHECK (status IN ('filed','appealed','partial','realized','rejected','withdrawn')),
  updated_at timestamptz NOT NULL DEFAULT now(), revision BIGINT NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS mb.claim_credit (                    -- CALC-044 realized credits
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  claim_id UUID NOT NULL REFERENCES mb.claim(id),
  amount NUMERIC(18,4) NOT NULL CHECK (amount > 0),
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  units INT CHECK (units IS NULL OR units > 0),
  received_on DATE NOT NULL, reference TEXT CHECK (reference IS NULL OR length(reference) <= 120),
  created_by UUID, created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS alert.alert_rule (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  rule_type TEXT NOT NULL,
  category TEXT NOT NULL CHECK (category IN ('product','financial','performance','inventory','advertising','system')),
  priority TEXT NOT NULL CHECK (priority IN ('major','minor')),
  params JSONB NOT NULL DEFAULT '{}'::jsonb,
  dedup_ttl_hours INT NOT NULL DEFAULT 24 CHECK (dedup_ttl_hours BETWEEN 1 AND 720),
  escalate_after_hours INT NOT NULL DEFAULT 24 CHECK (escalate_after_hours BETWEEN 1 AND 720),
  channels TEXT[] NOT NULL DEFAULT '{in_app}',
  recipients UUID[] NOT NULL DEFAULT '{}',                    -- workspace users
  excluded_products UUID[] NOT NULL DEFAULT '{}', excluded_stores UUID[] NOT NULL DEFAULT '{}',
  enabled BOOLEAN NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1,
  CHECK (channels <@ ARRAY['in_app','email']::text[]),
  UNIQUE (workspace_id, rule_type)
);
CREATE TABLE IF NOT EXISTS alert.alert (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  rule_id UUID REFERENCES alert.alert_rule(id),
  rule_type TEXT NOT NULL, priority TEXT NOT NULL CHECK (priority IN ('major','minor')),
  store_id UUID REFERENCES ws.store(id), variant_id UUID REFERENCES cost.product_variant(id),
  entity_ref JSONB NOT NULL DEFAULT '{}'::jsonb,
  dedup_hash TEXT NOT NULL,
  description TEXT NOT NULL, comment TEXT CHECK (comment IS NULL OR length(comment) <= 500),
  raised_at timestamptz NOT NULL DEFAULT now(), resolved_at timestamptz, resolved_by UUID,
  delivered JSONB NOT NULL DEFAULT '{}'::jsonb,
  revision BIGINT NOT NULL DEFAULT 1
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_alert_dedup_open ON alert.alert (workspace_id, dedup_hash)
  WHERE resolved_at IS NULL;
CREATE INDEX IF NOT EXISTS ix_alert_open ON alert.alert (workspace_id, resolved_at, priority);

GRANT SELECT, INSERT, UPDATE ON mb.reimbursement_candidate, mb.claim, alert.alert_rule, alert.alert TO app_rw;
GRANT SELECT, INSERT ON mb.claim_credit TO app_rw;
DO $$ DECLARE tbl text; BEGIN
  FOREACH tbl IN ARRAY ARRAY['mb.reimbursement_candidate','mb.claim','mb.claim_credit',
                             'alert.alert_rule','alert.alert'] LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid=tbl::regclass AND polname='workspace_isolation') THEN
      EXECUTE format('CREATE POLICY workspace_isolation ON %s TO app_rw USING
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid) WITH CHECK
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid)', tbl);
    END IF;
  END LOOP;
END $$;
