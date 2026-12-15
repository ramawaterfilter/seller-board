# ruff: noqa: E501
"""Synthetic B2B masters (FIX-B2B-001, atlas §SCR-122) for the demo / test workspaces: the India
entity's B2B store and tax settings, one approved HSN rate (⚠ illustrative, not CA-confirmed),
number series for FY 2026-27 and three customers with synthetic SYNTH GSTINs. Idempotent.
Rates need a maker and a different checker, so both users are passed in."""

from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import text

NS = uuid5(NAMESPACE_URL, "rci:synthetic:b2b")
CUSTOMERS = (  # code, name, type, state, GSTIN, terms, limit, tds
    ("C-001", "Distributor 0001", "distributor", "33", "33SYNTH0001A1ZQ", 30, "50000", False),
    ("C-002", "Dealer 0002", "dealer", "29", "29SYNTH0002B1ZC", 45, "100000", False),
    ("C-003", "Institution 0003", "institution", "27", "27SYNTH0003C1ZD", 30, None, True),
)


def _id(workspace, *parts):
    return uuid5(NS, ":".join([str(workspace), *map(str, parts)]))


def seed_b2b(conn, workspace, maker_id, checker_id) -> dict:
    conn.execute(text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(workspace)})
    entity = conn.execute(
        text("""SELECT id FROM ws.legal_entity WHERE workspace_id = :ws AND country IN ('IN', 'India')
                ORDER BY name LIMIT 1"""),
        {"ws": workspace},
    ).scalar_one()
    store = _id(workspace, "store")
    params = {"ws": workspace, "e": entity, "store": store, "mk": maker_id, "ck": checker_id}
    conn.execute(
        text("""INSERT INTO ws.store (id, workspace_id, name, channel, market, currency, timezone,
                legal_entity_id) VALUES (:store, :ws, 'B2B India (SYNTH)', 'b2b', 'IN', 'INR',
                'Asia/Kolkata', :e) ON CONFLICT DO NOTHING"""),
        params,
    )
    conn.execute(
        text("""INSERT INTO tax.entity_setting (legal_entity_id, workspace_id, state_code, gstin)
                VALUES (:e, :ws, '33', '33SYNTH0009Z1Z3') ON CONFLICT DO NOTHING"""),
        params,
    )
    conn.execute(
        text("""INSERT INTO tax.hsn_rate (id, workspace_id, hsn_code, description, gst_rate,
                effective_from, source_note, maker_id, checker_id, approved_at)
                VALUES (:id, :ws, '8421', 'Filters (illustrative demo rate)', 0.18, '2026-01-01',
                'Synthetic demo rate - not CA-confirmed', :mk, :ck, now()) ON CONFLICT DO NOTHING"""),
        params | {"id": _id(workspace, "rate", "8421")},
    )
    for doc_type, prefix, mode in (
        ("invoice", "B2B/26-27/", "internal"),
        ("credit_note", "", "external"),
    ):
        conn.execute(
            text("""INSERT INTO b2b.doc_series (workspace_id, legal_entity_id, fy, doc_type, prefix,
                    pad_width, numbering_mode) VALUES (:ws, :e, '2026-27', :t, :p, 4, :m)
                    ON CONFLICT DO NOTHING"""),
            params | {"t": doc_type, "p": prefix, "m": mode},
        )
    territory = _id(workspace, "territory", "SOUTH")
    conn.execute(
        text("""INSERT INTO b2b.territory (id, workspace_id, legal_entity_id, code, name)
                VALUES (:id, :ws, :e, 'SOUTH', 'South') ON CONFLICT DO NOTHING"""),
        params | {"id": territory},
    )
    salesperson = _id(workspace, "salesperson", "SP-01")
    conn.execute(
        text("""INSERT INTO b2b.salesperson (id, workspace_id, legal_entity_id, code, display_name,
                territory_id) VALUES (:id, :ws, :e, 'SP-01', 'Salesperson 01', :t) ON CONFLICT DO NOTHING"""),
        params | {"id": salesperson, "t": territory},
    )
    ids = {}
    for code, name, kind, state, gstin, terms, limit, tds in CUSTOMERS:
        ids[code] = _id(workspace, "customer", code)
        conn.execute(
            text("""INSERT INTO b2b.customer (id, workspace_id, legal_entity_id, customer_code, legal_name,
                    customer_type, gstin, state_code, place_of_supply_default, credit_terms_days,
                    credit_limit, credit_limit_currency, salesperson_id, territory_id, tds_194q_deductor)
                    VALUES (:id, :ws, :e, :code, :name, :kind, :gstin, :st, :st, :terms, :lim,
                    CASE WHEN :has_lim THEN 'INR' END, :sp, :t, :tds) ON CONFLICT DO NOTHING"""),
            params
            | {
                "id": ids[code],
                "code": code,
                "name": name,
                "kind": kind,
                "gstin": gstin,
                "st": state,
                "terms": terms,
                "lim": limit,
                "has_lim": limit is not None,
                "sp": salesperson,
                "t": territory,
                "tds": tds,
            },
        )
    return {"entity": entity, "store": store, "customers": ids}
