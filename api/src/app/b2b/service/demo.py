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
                legal_entity_id, tax_basis) VALUES (:store, :ws, 'B2B India (SYNTH)', 'b2b', 'IN', 'INR',
                'Asia/Kolkata', :e, 'exclusive') ON CONFLICT DO NOTHING"""),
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
        ("export_invoice", "EXP/26-27/", "internal"),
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


def seed_b2b_documents(conn, workspace, maker_id, checker_id, today, count: int = 8) -> list:
    """Posted synthetic invoices over recent weeks of FY 2026-27 (through the same draft ->
    approve -> post services, maker != checker) and one receipt, so the B2B channel shows in the
    P&L, collections and performance screens. Idempotent per workspace."""
    from datetime import timedelta
    from decimal import Decimal

    from app.b2b.service import invoices, receivables, workflow
    from app.tax.domain.gst import india_fy

    done = conn.execute(
        text("SELECT count(*) FROM b2b.invoice WHERE workspace_id = :ws AND source = 'manual'"),
        {"ws": workspace},
    ).scalar_one()
    if done or india_fy(today) != "2026-27":  # number series are seeded for FY 2026-27 only
        return []
    fy_start = today.replace(year=2026, month=4, day=1)
    ids = {
        r[0]: r[1]
        for r in conn.execute(
            text("SELECT variant_sku, id FROM cost.product_variant WHERE workspace_id = :ws"),
            {"ws": workspace},
        ).all()
    }
    wh = conn.execute(
        text("SELECT id FROM inv.warehouse WHERE workspace_id = :ws AND code = 'WH-IN-FACTORY'"),
        {"ws": workspace},
    ).scalar_one_or_none()
    if wh is None or not {"SKU-GF-17L", "SKU-CARBON-4", "SKU-CANDLE-2"} <= set(ids):
        return []
    made = []
    for k in range(count):
        day = max(fy_start, today - timedelta(days=6 * k + 2))
        code = CUSTOMERS[k % len(CUSTOMERS)][0]
        lines = [
            {
                "variant_id": ids["SKU-GF-17L"],
                "warehouse_id": wh,
                "hsn": "842121",
                "qty": Decimal(4 + k % 5),
                "list_price": Decimal("4200"),
                "disc_pct": Decimal("0.05"),
            }
        ]
        if k % 3 == 0:
            lines.append(
                {
                    "variant_id": ids["SKU-CARBON-4"],
                    "warehouse_id": wh,
                    "hsn": "842199",
                    "qty": Decimal(10),
                    "list_price": Decimal("1300"),
                    "disc_pct": Decimal("0"),
                }
            )
        if k % 4 == 1:  # a free sample now and then (GV-109 shape)
            lines.append(
                {
                    "variant_id": ids["SKU-CARBON-4"],
                    "warehouse_id": wh,
                    "hsn": "842199",
                    "qty": Decimal(2),
                    "list_price": Decimal("900"),
                    "disc_pct": Decimal("0"),
                    "foc": True,
                }
            )
        inv = invoices.create_draft(
            conn,
            workspace,
            maker_id,
            {
                "customer_id": _id(workspace, "customer", code),
                "doc_date": day,
                "lines": lines,
                "freight_charged": Decimal(300) if k % 2 else Decimal(0),
                "freight_borne": Decimal(450),
                "external_ref_type": "customer_po",
                "external_ref": f"SYNTH-PO-{k + 1:03d}",
            },
        )
        workflow.approve(conn, workspace, checker_id, inv["id"], 1)
        made.append(workflow.post(conn, workspace, checker_id, inv["id"], 2, None)["doc_no"])
    receivables.record_receipt(
        conn,
        workspace,
        maker_id,
        {
            "customer_id": _id(workspace, "customer", "C-001"),
            "receipt_date": today,
            "mode": "bank_transfer",
            "bank_ref": "SYNTH-UTR-0001",
            "amount_received": Decimal("20000"),
            "currency": "INR",
            "fx_rate": Decimal(1),
        },
    )
    return made
