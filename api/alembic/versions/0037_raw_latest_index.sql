-- "Latest raw version per object" reads (shopify_normalize latest(), inventory seen_locations,
-- data-quality unmapped_locations) filter object_type and order by connector, external id and
-- newest first. Every sync stores a new version of each inventory level, so without this index
-- they sort all versions (on disk) and pass the 5 s statement timeout as raw grows.
CREATE INDEX IF NOT EXISTS ix_raw_payload_latest
  ON ing.raw_payload (object_type, connector_id, external_id, received_at DESC);
ANALYZE ing.raw_payload;
