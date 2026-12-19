-- ing.due_sync_connectors takes each connector's latest job (ORDER BY queued_at DESC LIMIT 1);
-- without this index every scheduler tick scanned all jobs once per connector.
CREATE INDEX IF NOT EXISTS ix_sync_job_connector_queued
  ON ing.sync_job (connector_id, queued_at DESC);
ANALYZE ing.sync_job;
