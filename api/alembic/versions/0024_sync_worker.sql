-- WP-12 (REQ-123, CON-05): Postgres-backed queue for the Shopify sync worker ("jobs mirrored in
-- Postgres", ADR-001). The runtime role app_rw stays under RLS; these three SECURITY DEFINER
-- functions are its only cross-workspace view, and each returns/changes sync-job bookkeeping only
-- (no payloads, no credentials). EXECUTE is granted to app_rw alone.
-- The owner (the migration role) must bypass RLS (superuser or BYPASSRLS) because the ing tables
-- FORCE row level security; otherwise the functions see no rows. Additive only.

-- Oldest queued job, claimed atomically: SKIP LOCKED lets several workers poll safely, and the
-- claim marks it running so no second worker can take it (run_sync re-stamps started_at).
CREATE OR REPLACE FUNCTION ing.claim_sync_job()
RETURNS TABLE (id uuid, workspace_id uuid, connector_id uuid, params jsonb, trace_id text)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, ing AS $$
  UPDATE ing.sync_job j SET state = 'running', started_at = now()
  WHERE j.id = (SELECT q.id FROM ing.sync_job q WHERE q.state = 'queued'
                ORDER BY q.queued_at, q.id LIMIT 1 FOR UPDATE SKIP LOCKED)
  RETURNING j.id, j.workspace_id, j.connector_id, j.params, j.trace_id
$$;

-- A worker that died mid-job leaves it running; fail it so the connector can sync again.
-- The age is floored at 15 minutes so no caller can fail live jobs.
CREATE OR REPLACE FUNCTION ing.fail_stale_sync_jobs(p_age interval)
RETURNS integer
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, ing AS $$
  WITH swept AS (
    UPDATE ing.sync_job SET state = 'failed', error_code = 'SYNC_INTERRUPTED', finished_at = now()
    WHERE state = 'running'
      AND started_at < now() - GREATEST(p_age, interval '15 minutes')
    RETURNING 1)
  SELECT count(*)::integer FROM swept
$$;

-- Connectors due for a scheduled sync. A scheduled sync runs with the permissions of the person
-- who last asked for a sync (params.requested_by of the newest job that names one); a connector
-- nobody has synced yet is skipped. A failure backs the connector off for min(interval, 1 hour).
CREATE OR REPLACE FUNCTION ing.due_sync_connectors(p_interval interval)
RETURNS TABLE (workspace_id uuid, connector_id uuid, requested_by uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, ing AS $$
  SELECT c.workspace_id, c.id, r.requested_by
  FROM ing.connector c
  JOIN ws.workspace w ON w.id = c.workspace_id AND NOT w.demo_mode
  CROSS JOIN LATERAL (
    SELECT (j.params->>'requested_by')::uuid AS requested_by
    FROM ing.sync_job j
    WHERE j.connector_id = c.id
      AND j.params->>'requested_by' ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    ORDER BY j.queued_at DESC LIMIT 1) r
  WHERE c.status = 'connected' AND NOT c.kill_switch
    AND NOT EXISTS (SELECT 1 FROM ing.sync_job a
                    WHERE a.connector_id = c.id AND a.state IN ('queued', 'running'))
    AND (c.sync_due OR c.last_success_at IS NULL
         OR c.last_success_at < now() - GREATEST(p_interval, interval '15 minutes'))
    AND (c.last_error_at IS NULL
         OR c.last_error_at < now() - LEAST(GREATEST(p_interval, interval '15 minutes'),
                                            interval '1 hour'))
  ORDER BY c.workspace_id, c.id
$$;

REVOKE ALL ON FUNCTION ing.claim_sync_job(), ing.fail_stale_sync_jobs(interval),
  ing.due_sync_connectors(interval) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ing.claim_sync_job(), ing.fail_stale_sync_jobs(interval),
  ing.due_sync_connectors(interval) TO app_rw;
