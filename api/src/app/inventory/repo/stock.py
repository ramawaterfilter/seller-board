"""SQL for warehouses, location mapping and stock feeds (WP-15). Feed locations use the
location_map source '3pl_file'; a mapping whose warehouse_id is NULL means "not stock"."""

import json
from uuid import UUID

from sqlalchemy import text

FEED_SOURCE = "3pl_file"
WAREHOUSE = "id, code, name, kind, stock_source, revision"
FEED = """id, name, url, active, interval_minutes, last_run_at, last_status, last_rows,
          created_at, revision"""
# Warehouses whose stock comes from a feed: pinned to 'feed', or automatic and covered by a
# location of an active feed. Shopify levels for these are skipped (never double-counted).
FEED_OWNED = """SELECT w.id FROM inv.warehouse w WHERE w.workspace_id = :ws
  AND (w.stock_source = 'feed' OR (w.stock_source IS NULL AND EXISTS (
    SELECT 1 FROM inv.location_map m WHERE m.warehouse_id = w.id AND m.source = '3pl_file')
    AND EXISTS (SELECT 1 FROM inv.stock_feed f WHERE f.workspace_id = w.workspace_id
                AND f.active)))"""


def _all(conn, sql: str, **params) -> list[dict]:
    return [dict(r) for r in conn.execute(text(sql), params).mappings()]


def _one(conn, sql: str, **params) -> dict | None:
    row = conn.execute(text(sql), params).mappings().one_or_none()
    return None if row is None else dict(row)


def feed_owned(conn, workspace: UUID) -> set:
    return {r["id"] for r in _all(conn, FEED_OWNED, ws=workspace)}


# --- warehouses -------------------------------------------------------------------------------
def warehouses(conn, workspace: UUID) -> list[dict]:
    return _all(
        conn,
        f"""SELECT {WAREHOUSE}, coalesce((SELECT array_agg(m.location ORDER BY m.location)
                   FROM inv.location_map m WHERE m.warehouse_id = w.id), '{{}}') AS locations
            FROM inv.warehouse w WHERE w.workspace_id = :ws ORDER BY w.code""",
        ws=workspace,
    )


def warehouse(conn, workspace: UUID, warehouse_id: UUID, lock: bool = False) -> dict | None:
    sql = f"SELECT {WAREHOUSE} FROM inv.warehouse WHERE id = :id AND workspace_id = :ws"
    return _one(conn, sql + (" FOR UPDATE" if lock else ""), id=warehouse_id, ws=workspace)


def code_taken(conn, workspace: UUID, code: str) -> bool:
    return bool(
        conn.execute(
            text("SELECT 1 FROM inv.warehouse WHERE workspace_id = :ws AND code = :c"),
            {"ws": workspace, "c": code},
        ).first()
    )


def insert_warehouse(conn, workspace: UUID, data: dict) -> dict:
    return _one(
        conn,
        f"""INSERT INTO inv.warehouse (workspace_id, code, name, kind, stock_source)
            VALUES (:ws, :code, :name, :kind, :stock_source) RETURNING {WAREHOUSE}""",
        ws=workspace,
        **data,
    )


def update_warehouse(conn, workspace: UUID, warehouse_id: UUID, changes: dict) -> dict:
    sets = ", ".join(f"{k} = :{k}" for k in changes)  # keys come from the pydantic model
    return _one(
        conn,
        f"""UPDATE inv.warehouse SET {sets}, revision = revision + 1
            WHERE id = :id AND workspace_id = :ws RETURNING {WAREHOUSE}""",
        id=warehouse_id,
        ws=workspace,
        **changes,
    )


# --- locations --------------------------------------------------------------------------------
def seen_locations(conn, workspace: UUID) -> list[dict]:
    """Every location the workspace knows: mapped ones, Shopify inventory-level locations (latest
    raw level per object) and locations named by each feed's latest run."""
    return _all(
        conn,
        """WITH seen AS (
             SELECT DISTINCT 'shopify_location' AS source, l.body->'location'->>'name' AS location
             FROM (SELECT DISTINCT ON (r.connector_id, r.external_id) r.body
                   FROM ing.raw_payload r
                   WHERE r.workspace_id = :ws AND r.object_type = 'inventory_level'
                   ORDER BY r.connector_id, r.external_id, r.received_at DESC) l
             UNION
             SELECT '3pl_file', unnest(x.locations) FROM (
               SELECT DISTINCT ON (feed_id) locations FROM inv.stock_feed_run
               WHERE workspace_id = :ws ORDER BY feed_id, created_at DESC) x
             UNION
             SELECT source, location FROM inv.location_map WHERE workspace_id = :ws)
           SELECT s.source, s.location, m.id IS NOT NULL AS mapped, m.warehouse_id, m.revision
           FROM seen s LEFT JOIN inv.location_map m ON m.workspace_id = :ws
             AND m.source = s.source AND m.location = s.location
           WHERE s.location IS NOT NULL
           ORDER BY m.id IS NOT NULL, s.source, s.location""",
        ws=workspace,
    )


def location(conn, workspace: UUID, source: str, name: str) -> dict | None:
    return _one(
        conn,
        """SELECT id, warehouse_id, revision FROM inv.location_map
           WHERE workspace_id = :ws AND source = :s AND location = :l FOR UPDATE""",
        ws=workspace,
        s=source,
        l=name,
    )


def save_location(conn, workspace: UUID, source: str, name: str, warehouse_id) -> dict:
    return _one(
        conn,
        """INSERT INTO inv.location_map (workspace_id, source, location, warehouse_id)
           VALUES (:ws, :s, :l, :w) ON CONFLICT (workspace_id, source, location)
           DO UPDATE SET warehouse_id = EXCLUDED.warehouse_id,
                         revision = inv.location_map.revision + 1
           RETURNING source, location, warehouse_id, revision""",
        ws=workspace,
        s=source,
        l=name,
        w=warehouse_id,
    )


def feed_locations(conn, workspace: UUID) -> dict:
    """Feed location name -> warehouse id (None = not stock)."""
    rows = conn.execute(
        text("""SELECT location, warehouse_id FROM inv.location_map
                WHERE workspace_id = :ws AND source = '3pl_file'"""),
        {"ws": workspace},
    ).all()
    return dict(rows)


# --- feeds ------------------------------------------------------------------------------------
def feeds(conn, workspace: UUID) -> list[dict]:
    return _all(
        conn,
        f"SELECT {FEED} FROM inv.stock_feed WHERE workspace_id = :ws ORDER BY name",
        ws=workspace,
    )


def feed(conn, workspace: UUID, feed_id: UUID, lock: bool = False) -> dict | None:
    sql = f"SELECT {FEED} FROM inv.stock_feed WHERE id = :id AND workspace_id = :ws"
    return _one(conn, sql + (" FOR UPDATE" if lock else ""), id=feed_id, ws=workspace)


def insert_feed(conn, workspace: UUID, user: UUID, data: dict) -> dict:
    return _one(
        conn,
        f"""INSERT INTO inv.stock_feed (workspace_id, name, url, active, interval_minutes,
              created_by) VALUES (:ws, :name, :url, :active, :interval_minutes, :u)
            RETURNING {FEED}""",
        ws=workspace,
        u=user,
        **data,
    )


def update_feed(conn, workspace: UUID, feed_id: UUID, changes: dict) -> dict:
    sets = ", ".join(f"{k} = :{k}" for k in changes)  # keys come from the pydantic model
    return _one(
        conn,
        f"""UPDATE inv.stock_feed SET {sets}, revision = revision + 1
            WHERE id = :id AND workspace_id = :ws RETURNING {FEED}""",
        id=feed_id,
        ws=workspace,
        **changes,
    )


def last_runs(conn, workspace: UUID) -> dict:
    """feed id -> its latest run (problems capped at 50)."""
    rows = _all(
        conn,
        """SELECT DISTINCT ON (feed_id) feed_id, trigger, status, rows, snapshots, created_at,
                  jsonb_path_query_array(problems, '$[0 to 49]') AS problems, locations
           FROM inv.stock_feed_run WHERE workspace_id = :ws
           ORDER BY feed_id, created_at DESC""",
        ws=workspace,
    )
    return {r.pop("feed_id"): r for r in rows}


def record_run(conn, workspace: UUID, feed_id: UUID, run: dict) -> None:
    conn.execute(
        text("""INSERT INTO inv.stock_feed_run (workspace_id, feed_id, trigger, status, rows,
                  snapshots, problems, locations, trace_id, requested_by)
                VALUES (:ws, :f, :trigger, :status, :rows, :snapshots, CAST(:problems AS jsonb),
                        :locations, :trace, :u)"""),
        {
            "ws": workspace,
            "f": feed_id,
            **run,
            "problems": json.dumps(run["problems"][:500]),
        },
    )
    if run["trigger"] != "validate":
        conn.execute(
            text("""UPDATE inv.stock_feed SET last_run_at = now(), last_status = :s,
                      last_rows = :r WHERE id = :f AND workspace_id = :ws"""),
            {"s": run["status"], "r": run["rows"], "f": feed_id, "ws": workspace},
        )


def claim_due_feed(conn) -> dict | None:
    """Cross-workspace claim through the SECURITY DEFINER function (no workspace set)."""
    return _one(conn, "SELECT * FROM inv.claim_due_stock_feed()")


# --- feed apply -------------------------------------------------------------------------------
def variants_by_sku(conn, workspace: UUID, skus: list[str]) -> dict:
    """SKU -> set of variant ids, by the variant's own SKU or a channel SKU mapping."""
    out: dict = {}
    for sku, variant in conn.execute(
        text("""SELECT v.variant_sku, v.id FROM cost.product_variant v
                WHERE v.workspace_id = :ws AND v.deleted_at IS NULL AND v.variant_sku = ANY(:k)
                UNION
                SELECT m.channel_sku, m.variant_id FROM cost.sku_map m
                WHERE m.workspace_id = :ws AND m.channel_sku = ANY(:k)
                  AND (m.valid_to IS NULL OR m.valid_to >= current_date)"""),
        {"ws": workspace, "k": skus},
    ).all():
        out.setdefault(sku, set()).add(variant)
    return out


def store_timezone(conn, workspace: UUID) -> str:
    tz = conn.execute(
        text("SELECT timezone FROM ws.store WHERE workspace_id = :ws ORDER BY created_at LIMIT 1"),
        {"ws": workspace},
    ).scalar_one_or_none()
    return tz or "UTC"


def write_snapshot(conn, workspace: UUID, warehouse_id, variant_id, day, available: int) -> None:
    conn.execute(
        text("""INSERT INTO inv.stock_snapshot (workspace_id, warehouse_id, variant_id, day,
                  available, reserved, source) VALUES (:ws, :w, :v, :d, :a, 0, 'feed')
                ON CONFLICT (warehouse_id, variant_id, day) DO UPDATE SET
                  available = EXCLUDED.available, reserved = 0, source = EXCLUDED.source"""),
        {"ws": workspace, "w": warehouse_id, "v": variant_id, "d": day, "a": available},
    )


def shopify_snapshot_keys(conn, workspace, day) -> set:
    """(warehouse, variant) of the day's Shopify-sourced snapshots (to zero stale ones)."""
    return set(
        conn.execute(
            text("""SELECT warehouse_id, variant_id FROM inv.stock_snapshot
                    WHERE workspace_id = :ws AND day = :d AND source = 'shopify'"""),
            {"ws": workspace, "d": day},
        ).all()
    )


def upsert_shopify_snapshot(conn, params: dict) -> None:
    conn.execute(
        text("""INSERT INTO inv.stock_snapshot (workspace_id, warehouse_id, variant_id, day,
                  available, reserved, source) VALUES (:ws, :w, :v, :d, :a, :r, 'shopify')
                ON CONFLICT (warehouse_id, variant_id, day) DO UPDATE SET
                  available = EXCLUDED.available, reserved = EXCLUDED.reserved,
                  source = EXCLUDED.source"""),
        params,
    )
