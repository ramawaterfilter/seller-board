-- WP-12 (REQ-123, spec §5.3 / §7.1): automatic sync retries. Additive only (Owner decision
-- 2026-12-16: no CHECK change). "retrying" is a queued job with next_retry_at set and "dead" is
-- a failed job with error_code SYNC_DEAD (alert SYNC_DEAD, RB-02); the API reports both names.
ALTER TABLE ing.sync_job ADD COLUMN IF NOT EXISTS attempt INT NOT NULL DEFAULT 0;
ALTER TABLE ing.sync_job ADD COLUMN IF NOT EXISTS next_retry_at timestamptz;

-- Same contract as 0024, but a retry waits for its next_retry_at.
CREATE OR REPLACE FUNCTION ing.claim_sync_job()
RETURNS TABLE (id uuid, workspace_id uuid, connector_id uuid, params jsonb, trace_id text)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, ing AS $$
  UPDATE ing.sync_job j SET state = 'running', started_at = now()
  WHERE j.id = (SELECT q.id FROM ing.sync_job q
                WHERE q.state = 'queued' AND (q.next_retry_at IS NULL OR q.next_retry_at <= now())
                ORDER BY coalesce(q.next_retry_at, q.queued_at), q.id LIMIT 1 FOR UPDATE SKIP LOCKED)
  RETURNING j.id, j.workspace_id, j.connector_id, j.params, j.trace_id
$$;
REVOKE ALL ON FUNCTION ing.claim_sync_job() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ing.claim_sync_job() TO app_rw;
