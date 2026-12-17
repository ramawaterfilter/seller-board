-- WP-07 period close per store (REQ-174, F-D09; CALC-024 periods per account x month, GV-025;
-- spec §3.2 ws.period, §4.3). Owner decisions 2026-12-17. Additive only.
-- * Months close per store (ws.period.store_id set; the store's timezone sets the bounds). A
--   workspace-level row (store_id NULL, migration 0029) stays readable and still counts as closed
--   for every store of the workspace; new closes are per store.
-- * A restated order of a closed month keeps its closed-month lines; the difference is appended
--   to ledger.order_restatement and posts to the store's first open month (ORIGINAL:<month>).
-- * Settings that would alter a closed month are refused (PERIOD_CLOSED): cost batches (0029
--   guard, now per store), shipping / pick-pack / return profiles, payment-fee rules, order
--   inclusion rules, fee taxonomy classification, FX rates and the store's P&L settings.

-- Was month p_key of the store closed before p_recorded? (mirrors app.workspace.domain.periods)
CREATE OR REPLACE FUNCTION ws.closed_before(p_ws uuid, p_store uuid, p_key text, p_recorded timestamptz)
RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT EXISTS (SELECT 1 FROM ws.period p
    WHERE p.workspace_id = p_ws AND (p.store_id = p_store OR p.store_id IS NULL) AND p.grain = 'month'
      AND p.period_key = p_key AND p.is_closed AND p.closed_at < p_recorded)
$$;

-- CALC-024 / GV-025 per store: the day a fact of the store posts on (see 0029 ws.posted_day).
CREATE OR REPLACE FUNCTION ws.posted_day(p_ws uuid, p_store uuid, p_day date, p_recorded timestamptz)
RETURNS date LANGUAGE sql STABLE AS $$
  SELECT CASE WHEN NOT ws.closed_before(p_ws, p_store, to_char(p_day, 'YYYY-MM'), p_recorded) THEN p_day
    ELSE (SELECT min(c.m) FROM (
            SELECT (date_trunc('month', p_day) + interval '1 month')::date AS m
            UNION ALL
            SELECT (to_date(p.period_key, 'YYYY-MM') + interval '1 month')::date FROM ws.period p
            WHERE p.workspace_id = p_ws AND (p.store_id = p_store OR p.store_id IS NULL)
              AND p.grain = 'month' AND p.is_closed AND p.closed_at < p_recorded
              AND p.period_key > to_char(p_day, 'YYYY-MM')) c
          WHERE NOT ws.closed_before(p_ws, p_store, to_char(c.m, 'YYYY-MM'), p_recorded))
  END
$$;

-- The first closed month of the store (NULL store = any store of the workspace) between p_from
-- and p_to (NULL = no end), the month after the scope's last closed month, and the store.
CREATE OR REPLACE FUNCTION ws.closed_month_hit(p_ws uuid, p_store uuid, p_from date, p_to date)
RETURNS TABLE (period_key text, suggested_period text, store_id uuid, store_name text)
LANGUAGE sql STABLE AS $$
  WITH scope AS (
    SELECT p.period_key AS k, p.store_id AS st FROM ws.period p
    WHERE p.workspace_id = p_ws AND p.grain = 'month' AND p.is_closed
      AND (p_store IS NULL OR p.store_id IS NULL OR p.store_id = p_store))
  SELECT c.k, (SELECT to_char(to_date(max(x.k), 'YYYY-MM') + interval '1 month', 'YYYY-MM') FROM scope x),
         c.st, s.name
  FROM scope c LEFT JOIN ws.store s ON s.id = c.st
  WHERE c.k >= to_char(p_from, 'YYYY-MM') AND (p_to IS NULL OR c.k <= to_char(p_to, 'YYYY-MM'))
  ORDER BY c.k, c.st NULLS FIRST LIMIT 1
$$;

-- Raises 'PERIOD_CLOSED <month> <suggested> <store id or -> <store name>' (app.errors maps it to
-- 422 PERIOD_CLOSED with the month and store in details).
CREATE OR REPLACE FUNCTION ws.closed_month_guard(p_ws uuid, p_store uuid, p_from date, p_to date)
RETURNS void LANGUAGE plpgsql STABLE AS $$
DECLARE hit record;
BEGIN
  IF p_ws IS NULL OR p_from IS NULL THEN RETURN; END IF;
  SELECT * INTO hit FROM ws.closed_month_hit(p_ws, p_store, p_from, p_to);
  IF FOUND THEN
    RAISE EXCEPTION 'PERIOD_CLOSED % % % %', hit.period_key, hit.suggested_period,
      coalesce(hit.store_id::text, '-'), coalesce(hit.store_name, '');
  END IF;
END $$;

GRANT EXECUTE ON FUNCTION ws.closed_before(uuid, uuid, text, timestamptz),
  ws.posted_day(uuid, uuid, date, timestamptz), ws.closed_month_hit(uuid, uuid, date, date),
  ws.closed_month_guard(uuid, uuid, date, date) TO app_rw;

-- Restated orders of a closed month: signed differences per order line (new minus what the
-- book already counts), posted by the book on ws.posted_day(store, order's local day,
-- recorded_at) = the store's first open month. Append-only; the closed month's lines stay.
CREATE TABLE IF NOT EXISTS ledger.order_restatement (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  store_id UUID NOT NULL REFERENCES ws.store(id),
  order_id UUID NOT NULL REFERENCES ledger.order_header(id),
  external_line_id TEXT NOT NULL,
  channel_sku TEXT NOT NULL,
  variant_id UUID REFERENCES cost.product_variant(id),
  qty INT NOT NULL,                                   -- signed unit difference
  item_price NUMERIC(18,4) NOT NULL, item_tax NUMERIC(18,4) NOT NULL,
  promo_discount NUMERIC(18,4) NOT NULL,
  shipping_price NUMERIC(18,4) NOT NULL, shipping_tax NUMERIC(18,4) NOT NULL,
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  recorded_at timestamptz NOT NULL DEFAULT now(),
  raw_payload_id UUID,
  revision_id BIGINT NOT NULL REFERENCES ledger.revision(id)
);
CREATE INDEX IF NOT EXISTS ix_order_restatement_order ON ledger.order_restatement (order_id);
GRANT SELECT, INSERT ON ledger.order_restatement TO app_rw;   -- append-only
ALTER TABLE ledger.order_restatement ENABLE ROW LEVEL SECURITY;
ALTER TABLE ledger.order_restatement FORCE ROW LEVEL SECURITY;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid='ledger.order_restatement'::regclass
                 AND polname='workspace_isolation') THEN
    CREATE POLICY workspace_isolation ON ledger.order_restatement TO app_rw
      USING (workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid)
      WITH CHECK (workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid);
  END IF;
END $$;

-- Cost batches (replaces the 0029 body): per store; an all-store batch (store_id NULL) is
-- refused when any store has a closed month on or after its receipt date.
CREATE OR REPLACE FUNCTION cost.cost_batch_period_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND (OLD.variant_id, OLD.store_id, OLD.method, OLD.receipt_date,
      OLD.period_end, OLD.unit_cost, OLD.currency, OLD.deleted_at, OLD.duty_policy)
    IS NOT DISTINCT FROM (NEW.variant_id, NEW.store_id, NEW.method, NEW.receipt_date,
      NEW.period_end, NEW.unit_cost, NEW.currency, NEW.deleted_at, NEW.duty_policy) THEN
    RETURN NEW;  -- comment / labels only
  END IF;
  IF TG_OP = 'UPDATE' THEN
    PERFORM ws.closed_month_guard(OLD.workspace_id, OLD.store_id, OLD.receipt_date, NULL);
  END IF;
  PERFORM ws.closed_month_guard(NEW.workspace_id, NEW.store_id, NEW.receipt_date, NULL);
  RETURN NEW;
END $$;

-- Effective-dated profiles and rules (starts_on / ends_on, store_id NULL = all stores): the
-- days whose values change must not fall in a closed month. Moving only the end date changes
-- the days between the two ends; any other change, a delete or an insert changes the range.
CREATE OR REPLACE FUNCTION cost.effective_period_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  noise text[] := ARRAY['name', 'revision', 'updated_at', 'created_by', 'created_at'];
  o jsonb;
  n jsonb;
BEGIN
  IF TG_OP = 'INSERT' THEN
    PERFORM ws.closed_month_guard(NEW.workspace_id, NEW.store_id, NEW.starts_on, NEW.ends_on);
    RETURN NEW;
  END IF;
  o := to_jsonb(OLD) - noise;
  n := to_jsonb(NEW) - noise;
  IF o = n THEN RETURN NEW; END IF;
  IF (o - 'ends_on') = (n - 'ends_on') THEN
    PERFORM ws.closed_month_guard(NEW.workspace_id, NEW.store_id,
      least(OLD.ends_on, NEW.ends_on) + 1,
      CASE WHEN OLD.ends_on IS NULL OR NEW.ends_on IS NULL THEN NULL
           ELSE greatest(OLD.ends_on, NEW.ends_on) END);
    RETURN NEW;
  END IF;
  PERFORM ws.closed_month_guard(OLD.workspace_id, OLD.store_id, OLD.starts_on, OLD.ends_on);
  PERFORM ws.closed_month_guard(NEW.workspace_id, NEW.store_id, NEW.starts_on, NEW.ends_on);
  RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER fulfilment_profile_period_guard BEFORE INSERT OR UPDATE
  ON cost.fulfilment_profile FOR EACH ROW EXECUTE FUNCTION cost.effective_period_guard();
CREATE OR REPLACE TRIGGER payment_fee_rule_period_guard BEFORE INSERT OR UPDATE
  ON cost.payment_fee_rule FOR EACH ROW EXECUTE FUNCTION cost.effective_period_guard();
CREATE OR REPLACE TRIGGER return_cost_profile_period_guard BEFORE INSERT OR UPDATE
  ON cost.return_cost_profile FOR EACH ROW EXECUTE FUNCTION cost.effective_period_guard();

-- Order inclusion rules (CALC-090) are not dated: a rule may not be added, changed or removed
-- while an order it matches posts in a closed month of its store.
-- ponytail: scans the scope's orders per rule write; rules change rarely.
CREATE OR REPLACE FUNCTION cost.rule_period_check(p_ws uuid, p_store uuid, p_type text, p_value text)
RETURNS void LANGUAGE plpgsql STABLE AS $$
DECLARE hit record;
BEGIN
  SELECT x.store_id, x.day INTO hit FROM (
    SELECT h.store_id, ws.posted_day(h.workspace_id, h.store_id,
             ((h.order_ts) AT TIME ZONE s.timezone)::date, h.created_at) AS day
    FROM ledger.order_header h JOIN ws.store s ON s.id = h.store_id
    WHERE h.workspace_id = p_ws AND (p_store IS NULL OR h.store_id = p_store)
      AND ((p_type = 'status' AND h.status = p_value)
        OR (p_type = 'channel' AND coalesce(h.sales_channel_detail, h.channel) = p_value)
        OR (p_type = 'tag' AND p_value = ANY(h.tags)))) x
  WHERE ws.closed_before(p_ws, x.store_id, to_char(x.day, 'YYYY-MM'), 'infinity')
  ORDER BY x.day LIMIT 1;
  IF FOUND THEN PERFORM ws.closed_month_guard(p_ws, hit.store_id, hit.day, hit.day); END IF;
END $$;
CREATE OR REPLACE FUNCTION cost.inclusion_rule_period_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE noise text[] := ARRAY['revision', 'updated_at', 'created_by', 'created_at'];
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF (to_jsonb(OLD) - noise) = (to_jsonb(NEW) - noise) THEN RETURN NEW; END IF;
    PERFORM cost.rule_period_check(OLD.workspace_id, OLD.store_id, OLD.rule_type, OLD.value);
  END IF;
  PERFORM cost.rule_period_check(NEW.workspace_id, NEW.store_id, NEW.rule_type, NEW.value);
  RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER order_inclusion_rule_period_guard BEFORE INSERT OR UPDATE
  ON cost.order_inclusion_rule FOR EACH ROW EXECUTE FUNCTION cost.inclusion_rule_period_guard();

-- Fee taxonomy (re)classification moves every fee event of the code between P&L lines: refused
-- while one of them posts in a closed month of its store.
CREATE OR REPLACE FUNCTION ledger.fee_taxonomy_period_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE hit record;
BEGIN
  SELECT x.store_id, x.day INTO hit FROM (
    SELECT f.store_id, ws.posted_day(f.workspace_id, f.store_id,
             ((f.posted_ts) AT TIME ZONE s.timezone)::date, f.recorded_at) AS day
    FROM ledger.fee_event f JOIN ws.store s ON s.id = f.store_id
    WHERE f.workspace_id = NEW.workspace_id AND f.taxonomy_id = NEW.id) x
  WHERE ws.closed_before(NEW.workspace_id, x.store_id, to_char(x.day, 'YYYY-MM'), 'infinity')
  ORDER BY x.day LIMIT 1;
  IF FOUND THEN PERFORM ws.closed_month_guard(NEW.workspace_id, hit.store_id, hit.day, hit.day); END IF;
  RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER fee_taxonomy_period_guard BEFORE UPDATE ON ledger.fee_taxonomy
  FOR EACH ROW WHEN ((OLD.pnl_line, OLD.is_inbound, OLD.amortize_daily, OLD.includes_gst)
    IS DISTINCT FROM (NEW.pnl_line, NEW.is_inbound, NEW.amortize_daily, NEW.includes_gst))
  EXECUTE FUNCTION ledger.fee_taxonomy_period_guard();

-- FX rates: the book uses the latest rate on or before a day, so a rate dated D reaches every
-- later day. A shared rate (workspace_id NULL) is checked against the workspace in session.
CREATE OR REPLACE FUNCTION ws.currency_rate_period_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE r record;
BEGIN
  IF TG_OP = 'DELETE' THEN r := OLD; ELSE r := NEW; END IF;
  IF TG_OP = 'UPDATE' THEN
    PERFORM ws.closed_month_guard(coalesce(OLD.workspace_id,
      NULLIF(current_setting('app.workspace_id', true), '')::uuid), NULL, OLD.rate_date, NULL);
  END IF;
  PERFORM ws.closed_month_guard(coalesce(r.workspace_id,
    NULLIF(current_setting('app.workspace_id', true), '')::uuid), NULL, r.rate_date, NULL);
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER currency_rate_period_guard BEFORE INSERT OR UPDATE OR DELETE
  ON ws.currency_rate FOR EACH ROW EXECUTE FUNCTION ws.currency_rate_period_guard();

-- Store settings that recompute past P&L (not effective-dated): refused while the store has a
-- closed month.
CREATE OR REPLACE FUNCTION ws.store_period_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  PERFORM ws.closed_month_guard(NEW.workspace_id, NEW.id, DATE '0001-01-01', NULL);
  RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER store_period_guard BEFORE UPDATE ON ws.store
  FOR EACH ROW WHEN ((OLD.timezone, OLD.currency, OLD.tax_basis, OLD.shipping_policy,
      OLD.refund_booking, OLD.refunded_cogs_policy, OLD.pending_returns_unsellable)
    IS DISTINCT FROM (NEW.timezone, NEW.currency, NEW.tax_basis, NEW.shipping_policy,
      NEW.refund_booking, NEW.refunded_cogs_policy, NEW.pending_returns_unsellable))
  EXECUTE FUNCTION ws.store_period_guard();
