-- WP-07 period close (REQ-174, F-D09; CALC-024, GV-025; spec §3.2 ws.period, §4.3). Additive only.
-- Workspace-level calendar months (store_id NULL); each store's local days of that month belong
-- to it. A closed month is frozen: facts recorded after the close post to the earliest month
-- that was open when they were recorded (lineage ORIGINAL:<month>); close_hash detects drift.
CREATE TABLE IF NOT EXISTS ws.period (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  store_id     UUID REFERENCES ws.store(id),      -- NULL = workspace-level period
  grain        TEXT NOT NULL CHECK (grain IN ('day','month','quarter','year')),
  period_key   TEXT NOT NULL,                     -- '2026-07'
  starts_at    timestamptz NOT NULL,              -- computed in the workspace timezone
  ends_at      timestamptz NOT NULL,
  is_closed    BOOLEAN NOT NULL DEFAULT false,    -- CALC-024, GV-025
  closed_at    timestamptz, closed_by UUID REFERENCES ws."user"(id),
  close_hash   TEXT,                              -- hash of the month's totals at close
  revision     BIGINT NOT NULL DEFAULT 1,
  created_at   timestamptz NOT NULL DEFAULT now(),
  CHECK (ends_at > starts_at),
  CHECK (is_closed = (closed_at IS NOT NULL AND close_hash IS NOT NULL)),
  CONSTRAINT ux_period_key UNIQUE NULLS NOT DISTINCT (workspace_id, store_id, grain, period_key)
);

GRANT SELECT, INSERT, UPDATE ON ws.period TO app_rw;  -- no DELETE: reopen, never remove
ALTER TABLE ws.period ENABLE ROW LEVEL SECURITY;
ALTER TABLE ws.period FORCE ROW LEVEL SECURITY;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid='ws.period'::regclass
                 AND polname='workspace_isolation') THEN
    CREATE POLICY workspace_isolation ON ws.period TO app_rw
      USING (workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid)
      WITH CHECK (workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid);
  END IF;
END $$;

-- When a refund / fee event was recorded (orders use order_header.created_at). Existing rows get
-- the migration time; no period can be closed before this migration.
ALTER TABLE ledger.refund_event ADD COLUMN IF NOT EXISTS recorded_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE ledger.fee_event ADD COLUMN IF NOT EXISTS recorded_at timestamptz NOT NULL DEFAULT now();

-- Was month p_key closed before p_recorded? (mirrors app.workspace.domain.periods.posting)
CREATE OR REPLACE FUNCTION ws.closed_before(p_ws uuid, p_key text, p_recorded timestamptz)
RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT EXISTS (SELECT 1 FROM ws.period p
    WHERE p.workspace_id = p_ws AND p.store_id IS NULL AND p.grain = 'month'
      AND p.period_key = p_key AND p.is_closed AND p.closed_at < p_recorded)
$$;

-- CALC-024 / GV-025: the day a fact posts on. Its own (store-local) day, unless that month was
-- closed before the fact was recorded: then the first day of the earliest later month that was
-- still open at that time (the first month after a run of closed months).
-- ponytail: evaluated per row on read; materialize posted_period_key when volume makes it slow.
CREATE OR REPLACE FUNCTION ws.posted_day(p_ws uuid, p_day date, p_recorded timestamptz)
RETURNS date LANGUAGE sql STABLE AS $$
  SELECT CASE WHEN NOT ws.closed_before(p_ws, to_char(p_day, 'YYYY-MM'), p_recorded) THEN p_day
    ELSE (SELECT min(c.m) FROM (
            SELECT (date_trunc('month', p_day) + interval '1 month')::date AS m
            UNION ALL
            SELECT (to_date(p.period_key, 'YYYY-MM') + interval '1 month')::date FROM ws.period p
            WHERE p.workspace_id = p_ws AND p.store_id IS NULL AND p.grain = 'month'
              AND p.is_closed AND p.closed_at < p_recorded
              AND p.period_key > to_char(p_day, 'YYYY-MM')) c
          WHERE NOT ws.closed_before(p_ws, to_char(c.m, 'YYYY-MM'), p_recorded))
  END
$$;

GRANT EXECUTE ON FUNCTION ws.closed_before(uuid, text, timestamptz),
  ws.posted_day(uuid, date, timestamptz) TO app_rw;

-- Closed-period guard for COGS (spec §6.2 cost-batches: 422 PERIOD_CLOSED). A batch applies from
-- its receipt date to every later order until the next batch, so any change dated in or before
-- a closed month could move that month's COGS: refused, with the first month it may start in.
CREATE OR REPLACE FUNCTION cost.cost_batch_period_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  d date;
  first_closed text;
  last_closed text;
BEGIN
  IF TG_OP = 'UPDATE' AND (OLD.variant_id, OLD.store_id, OLD.method, OLD.receipt_date,
      OLD.period_end, OLD.unit_cost, OLD.currency, OLD.deleted_at, OLD.duty_policy)
    IS NOT DISTINCT FROM (NEW.variant_id, NEW.store_id, NEW.method, NEW.receipt_date,
      NEW.period_end, NEW.unit_cost, NEW.currency, NEW.deleted_at, NEW.duty_policy) THEN
    RETURN NEW;  -- comment / labels only
  END IF;
  d := CASE WHEN TG_OP = 'UPDATE' THEN least(OLD.receipt_date, NEW.receipt_date)
       ELSE NEW.receipt_date END;
  SELECT min(period_key), max(period_key) INTO first_closed, last_closed FROM ws.period
   WHERE workspace_id = NEW.workspace_id AND store_id IS NULL AND grain = 'month' AND is_closed
     AND period_key >= to_char(d, 'YYYY-MM');
  IF first_closed IS NOT NULL THEN
    RAISE EXCEPTION 'PERIOD_CLOSED % %', first_closed,
      to_char(to_date(last_closed, 'YYYY-MM') + interval '1 month', 'YYYY-MM');
  END IF;
  RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER cost_batch_period_guard BEFORE INSERT OR UPDATE ON cost.cost_batch
  FOR EACH ROW EXECUTE FUNCTION cost.cost_batch_period_guard();
