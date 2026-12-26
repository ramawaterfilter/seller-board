"""Marketplace uploads (WP-23, F-J06, REQ-186, SCR-138): validate_only -> commit of normalised
Amazon / Walmart CSV files, undo by compensating facts, fee-coverage attestation and settlement
reconciliation. Facts go through the raw-first ledger writer under the store's hidden upload
connector (cause manual_edit; the ledger.revision CHECK has no 'manual_upload'); the batch id
is the raw nonce so a re-upload after an undo is a new receipt. Every write is audited in its
transaction; validate_only writes nothing. Mapping rules: domain/uploads.py docstring."""

import hashlib
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4, uuid5

from app.advertising.service.manual import ensure_upload_account
from app.costing.service.order_rules import ensure_status_rule
from app.errors import AppError
from app.ingestion.domain import uploads as dom
from app.ingestion.repo import uploads as repo
from app.ledger.domain.facts import SpendDay
from app.ledger.service.writer import StoreRef, ingest, register_fee_code
from app.platform.audit import append_audit
from app.workspace.service.periods import require_open

UPLOAD_NS = UUID("7c1d2e3f-4a5b-4c6d-8e9f-0a1b2c3d4e5f")
AD_PLATFORM = {"amazon": "amazon_ads", "walmart": "walmart_connect"}
Q4 = Decimal("0.0001")


def money(amount, currency) -> dict:
    return {"amount": format(Decimal(amount).quantize(Q4), "f"), "currency": currency}


def _store(conn, workspace, store_id) -> dict:
    store = repo.store(conn, workspace, store_id)
    if store is None:
        raise AppError(404, "NOT_FOUND", "Amazon or Walmart store was not found.")
    if store["legal_entity_id"] is None:
        raise AppError(422, "STORE_ENTITY_MISSING", "Give the store a legal entity first.")
    return dict(store)


def _ref(conn, workspace, store: dict) -> StoreRef:
    """The store's hidden upload connector and ad account (created on first use)."""
    connector = uuid5(UPLOAD_NS, f"{workspace}:{store['id']}")
    repo.insert_connector(
        conn,
        {
            "id": connector,
            "ws": workspace,
            "store": store["id"],
            "config": {"manual_marketplace_upload": True, "store_id": str(store["id"])},
            "ref": f"manual:marketplace_upload/{connector}",
        },
    )
    ensure_upload_account(
        conn,
        {
            "ws": workspace,
            "connector": connector,
            "platform": AD_PLATFORM[store["channel"]],
            "ext": f"UPLOAD-{store['id']}",
            "entity": store["legal_entity_id"],
            "currency": store["currency"],
            "tz": store["timezone"],
            "store": store["id"],
        },
    )
    return StoreRef(store["id"], workspace, store["channel"], store["legal_entity_id"], connector)


async def _audited(db, workspace, actor, trace_id, action, fn, entity_type="upload_batch"):
    async with db.transaction(workspace) as session:
        entity, after, out = await session.run_sync(fn)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action=action,
            trace_id=trace_id,
            entity_type=entity_type,
            entity_id=str(entity),
            after=after,
        )
    return out


# ---- templates and overview -----------------------------------------------------------------
def template(report_type: str, example: bool) -> dict:
    name, content = dom.template(report_type, example)
    return {"file_name": name, "content": content}


def _batch_out(b: dict) -> dict:
    if b["coverage_revision"] is None:
        coverage = "none"
    elif b["status"] == "committed" and b["coverage_revision"] == b["current_revision"]:
        coverage = "current"
    else:
        coverage = "superseded"
    return {
        "id": str(b["id"]),
        "store_id": str(b["store_id"]),
        "store_name": b["store_name"],
        "channel": b["channel"],
        "report_type": b["report_type"],
        "file_name": b["file_name"],
        "row_count": b["row_count"],
        "status": b["status"],
        "created_at": b["created_at"].isoformat(),
        "created_by": b["created_by"],
        "fee_coverage": coverage,
    }


async def overview(db, workspace) -> dict:
    async with db.transaction(workspace) as session:
        stores, batches, summary = await session.run_sync(
            lambda c: (
                repo.stores(c, workspace),
                repo.batches(c, workspace),
                repo.summary(c, workspace),
            )
        )
    return {
        "stores": [
            {
                "id": str(s["id"]),
                "name": s["name"],
                "channel": s["channel"],
                "currency": s["currency"],
                "timezone": s["timezone"],
            }
            for s in stores
        ],
        "batches": [_batch_out(b) for b in batches],
        "summary": {
            "active_records": summary["active_records"],
            "unlinked_records": summary["unlinked_records"],
            "last_import": summary["last_import"].isoformat() if summary["last_import"] else None,
        },
    }


async def reconciliation(db, workspace) -> dict:
    async with db.transaction(workspace) as session:
        rows, summary = await session.run_sync(
            lambda c: (repo.reconciliation(c, workspace), repo.summary(c, workspace))
        )
    items = []
    for r in rows:
        difference = Decimal(r["deposit"]) - Decimal(r["linked"])
        if r["movement_count"] == 0:
            state = "no_linked_movements"
        else:
            state = "balanced" if difference == 0 else "variance"
        items.append(
            {
                "store_name": r["store_name"],
                "channel": r["channel"],
                "settlement_id": r["settlement_id"],
                "date": r["settled_on"].isoformat(),
                "deposit": money(r["deposit"], r["currency"]),
                "linked": money(r["linked"], r["currency"]),
                "movement_count": r["movement_count"],
                "difference": money(difference, r["currency"]),
                "state": state,
            }
        )
    return {"items": items, "unlinked_records": summary["unlinked_records"]}


# ---- validation -----------------------------------------------------------------------------
def _links(conn, workspace, store_id, report_type, accepted: list[dict]) -> dom.Links:
    orders = {}
    order_dates = {}
    if report_type in ("orders", "refunds", "fees"):
        active = repo.active_records(conn, workspace, store_id, "orders")
        orders = {dom.line_key(r): r for r in active.values()}
        order_dates = {r["order_id"]: r["date"] for r in active.values()}
    refunds: dict = {}
    if report_type == "refunds":
        for r in repo.active_records(conn, workspace, store_id, "refunds").values():
            revenue, qty = refunds.get(dom.line_key(r), (Decimal(0), 0))
            refunds[dom.line_key(r)] = (
                revenue + Decimal(r["refund_ex_tax"]),
                qty + int(r["returned_quantity"]),
            )
    days = sorted(dom.ad_dates(report_type, accepted))
    ad_days = (
        {d.isoformat(): Decimal(v) for d, v in repo.ad_totals(
            conn, workspace, store_id, [date.fromisoformat(d) for d in days]
        ).items()}
        if days
        else {}
    )  # fmt: skip
    return dom.Links(orders, refunds, ad_days, order_dates)


def validate(
    conn, workspace, store: dict, report_type: str, content: str, account: str | None = None
) -> dict:
    """The preview result plus `_accepted` [(row, key, payload)] for the commit."""
    try:
        headers, rows, notes = dom.read_file(
            content, report_type, store["timezone"], account, store["currency"]
        )
    except dom.UploadError as exc:
        raise AppError(422, exc.code, exc.message) from None
    active = repo.active_records(conn, workspace, store["id"], report_type)
    seen: dict[str, dict] = {}
    preview, errors, accepted = [], [], []
    for n, cells in rows:
        try:
            r = dom.normalize(cells, headers, report_type, store["currency"])
            key = dom.record_key(report_type, r)
            old = active.get(key) or seen.get(key)
            if old is not None:
                if old == r:
                    preview.append(
                        {
                            "row": n,
                            "reference": dom.reference(report_type, r),
                            "status": "duplicate",
                            "reason": "Already imported.",
                        }
                    )
                    continue
                raise dom.RowError(
                    "*",
                    "IMPORT_CONFLICT",
                    "A different record already uses this source id. Undo the original batch"
                    " (and its dependents) before correcting it.",
                )
            seen[key] = r
            accepted.append((n, key, r))
            preview.append(
                {
                    "row": n,
                    "reference": dom.reference(report_type, r),
                    "status": "new",
                    "reason": "",
                }
            )
        except dom.RowError as exc:
            errors.append({"row": n, "field": exc.field, "code": exc.code, "message": exc.message})
            preview.append(
                {
                    "row": n,
                    "reference": _cell(cells, headers, report_type),
                    "status": "error",
                    "reason": exc.message,
                }
            )
    payloads = [r for _, _, r in accepted]
    linked = dom.check_links(
        report_type,
        [(n, r) for n, _, r in accepted],
        _links(conn, workspace, store["id"], report_type, payloads),
    )
    # a marketplace report (notes present) carries refunds and fees of earlier months' orders;
    # those rows are skipped, not refused, so the rest of the month can be committed
    skip_unlinked = bool(notes) and report_type in ("refunds", "fees")
    if linked:
        accepted = [a for a in accepted if a[0] not in linked]
        skipped = {n for n, m in linked.items() if skip_unlinked and m == dom.NOT_IMPORTED}
        for p in preview:
            if p["row"] in skipped:
                p.update(status="skipped", reason="Order not imported here (earlier month).")
            elif p["row"] in linked:
                p.update(status="error", reason=linked[p["row"]])
                errors.append(
                    {
                        "row": p["row"],
                        "field": "*",
                        "code": "IMPORT_LINK",
                        "message": linked[p["row"]],
                    }
                )
        payloads = [r for _, _, r in accepted]
        if skipped:
            notes.append(
                f"{len(skipped)} rows refer to orders not imported for this store (an earlier"
                " month's orders); they were skipped. Upload that month's report as orders, then"
                " this file again, to include them."
            )
    if payloads and report_type != "settlements":  # deposits never enter a period's P&L
        days = sorted(r["date"] for r in payloads)
        require_open(
            conn,
            workspace,
            store["id"],
            date.fromisoformat(days[0]),
            date.fromisoformat(days[-1]),
            "This upload",
        )
    errors.sort(key=lambda e: e["row"])
    return {
        "rows": len(rows),
        "new_count": len(accepted),
        "duplicate_count": sum(1 for p in preview if p["status"] == "duplicate"),
        "errors": errors,
        "warnings": notes + dom.warnings(report_type, payloads),
        "can_commit": bool(accepted) and not errors,
        "batch_id": None,
        "preview": preview[: dom.PREVIEW_ROWS],
        "_accepted": accepted,
    }


def _cell(cells, headers, report_type) -> str:
    name = "settlement_id" if report_type == "settlements" else "order_id"
    try:
        return cells[headers.index(name)].strip()
    except (ValueError, IndexError):
        return ""


# ---- commit ----------------------------------------------------------------------------------
def _sync_ad_days(conn, workspace, store: dict, ref: StoreRef, days: set[str], nonce: str) -> None:
    """Re-state the store's upload ad spend for `days` from the active records (CALC-079: one
    spend_source; the account is settlement-fed so its days are actuals, source 'api')."""
    if not days:
        return
    totals = repo.ad_totals(conn, workspace, store["id"], [date.fromisoformat(d) for d in days])
    facts = [
        SpendDay(
            AD_PLATFORM[store["channel"]],
            f"UPLOAD-{store['id']}",
            date.fromisoformat(d),
            Decimal(totals.get(date.fromisoformat(d), 0)),
            store["currency"],
            "api",
        )
        for d in sorted(days)
    ]
    ingest(conn, ref, facts, cause="manual_edit", nonce=nonce)


def _orders_by_id(rows: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(r["order_id"], []).append(r)
    return out


def _restate_orders(conn, workspace, store, ref, touched: set[str], undone: list[dict], nonce):
    """Re-ingest every touched order from its active rows; an order with none left is restated
    as status 'undone' with zeroed lines (write_order restates or posts a closed-month delta)."""
    active = _orders_by_id(
        list(repo.active_records(conn, workspace, store["id"], "orders").values())
    )
    live = {o: rows for o, rows in active.items() if o in touched}
    gone = {
        o: rows for o, rows in _orders_by_id(undone).items() if o in touched and o not in active
    }
    facts = dom.order_facts(
        live, store["timezone"], store["tax_basis"], store["currency"], "imported"
    )
    facts += dom.order_facts(
        gone, store["timezone"], store["tax_basis"], store["currency"], "undone"
    )
    return ingest(conn, ref, facts, cause="manual_edit", nonce=nonce)


def commit(
    conn, workspace, actor, store: dict, report_type: str, file_name: str, content: str,
    account: str | None = None,
):  # fmt: skip
    repo.lock_store(conn, store["id"])
    result = validate(conn, workspace, store, report_type, content, account)
    accepted = result.pop("_accepted")
    if result["errors"]:
        raise AppError(
            422,
            "IMPORT_HAS_ERRORS",
            "Fix the listed rows, then validate again.",
            {"fields": result["errors"][:200]},
        )
    if not accepted:
        raise AppError(422, "IMPORT_NOTHING_NEW", "No new rows: every record is already imported.")
    ref = _ref(conn, workspace, store)
    batch_id, b8 = uuid4(), None
    b8 = batch_id.hex[:8]
    repo.insert_batch(
        conn,
        {
            "id": batch_id,
            "ws": workspace,
            "store": store["id"],
            "connector": ref.connector_id,
            "type": report_type,
            "file": file_name[:200],
            "hash": hashlib.sha256(content.encode()).hexdigest(),
            "rows": len(accepted),
            "fee_revision": repo.fee_revision(conn, workspace, store["id"]),
            "user": actor,
        },
    )
    repo.insert_records(
        conn,
        [
            {"ws": workspace, "batch": batch_id, "row": n, "key": k, "payload": r}
            for n, k, r in accepted
        ],
    )
    rows = [r for _, _, r in accepted]
    tz, cur = store["timezone"], store["currency"]
    if report_type == "orders":
        register_fee_code(conn, ref, "shipping_charge", "shipping")
        register_fee_code(conn, ref, "overhead", "other")
        written = _restate_orders(
            conn, workspace, store, ref, {r["order_id"] for r in rows}, [], b8
        )
        ingest(
            conn,
            ref,
            dom.cost_fees(rows, tz, cur, b8, reverse=False),
            cause="manual_edit",
            nonce=b8,
        )
        if written.unmapped_skus:
            result["warnings"].append(
                f"{len(written.unmapped_skus)} SKUs are not mapped to a product yet; map them in"
                " Products & COGS so COGS and product views apply."
            )
    elif report_type == "refunds":
        ingest(
            conn,
            ref,
            dom.refund_facts(rows, tz, store["tax_basis"], cur, b8, reverse=False),
            cause="manual_edit",
            nonce=b8,
        )
    elif report_type == "fees":
        written = ingest(
            conn,
            ref,
            dom.marketplace_fees(rows, tz, cur, b8, reverse=False),
            cause="manual_edit",
            nonce=b8,
        )
        if written.unclassified_fee_codes:
            result["warnings"].append(
                f"{len(written.unclassified_fee_codes)} fee descriptions are not classified yet;"
                " they count as Unclassified until classified on the fee taxonomy screen."
            )
    else:
        repo.insert_settlements(
            conn,
            [
                {
                    "ws": workspace,
                    "store": store["id"],
                    "batch": batch_id,
                    "settlement_id": r["settlement_id"],
                    "settled_on": date.fromisoformat(r["date"]),
                    "deposit": Decimal(r["deposit"]),
                    "currency": r["currency"],
                }  # fmt: skip
                for r in rows
            ],
        )
    _sync_ad_days(conn, workspace, store, ref, dom.ad_dates(report_type, rows), b8)
    return result | {"batch_id": str(batch_id)}


async def import_file(db, workspace, actor, trace_id, data: dict) -> dict:
    report_type, content = data["report_type"], data["content"]
    account = data.get("account") or None
    if data["mode"] == "validate_only":  # writes nothing, not even audit
        async with db.transaction(workspace) as session:

            def run(conn):
                store = _store(conn, workspace, data["store_id"])
                out = validate(conn, workspace, store, report_type, content, account)
                out.pop("_accepted")
                return out

            return await session.run_sync(run)

    def run(conn):
        store = _store(conn, workspace, data["store_id"])
        out = commit(
            conn, workspace, actor, store, report_type, data["file_name"], content, account
        )
        after = {k: out[k] for k in ("rows", "new_count", "duplicate_count")}
        after |= {
            "report_type": report_type,
            "store_id": str(store["id"]),
            "file": data["file_name"][:200],
        }
        return out["batch_id"], after, out

    return await _audited(db, workspace, actor, trace_id, "marketplace_upload.committed", run)


# ---- undo -----------------------------------------------------------------------------------
def undo(conn, workspace, actor, batch_id) -> dict:
    b = repo.batch(conn, workspace, batch_id, lock=True)
    if b is None:
        raise AppError(404, "NOT_FOUND", "Upload batch was not found.")
    repo.lock_store(conn, b["store_id"])
    if b["status"] != "committed":
        raise AppError(422, "INVALID_STATE_TRANSITION", "This batch is not active.")
    store = _store(conn, workspace, b["store_id"])
    ref = _ref(conn, workspace, store)
    rows = repo.batch_records(conn, workspace, batch_id)
    b8 = UUID(str(batch_id)).hex[:8]
    nonce = f"{b8}~undo"
    tz, cur = store["timezone"], store["currency"]
    if b["report_type"] == "orders":
        if repo.dependents(conn, workspace, store["id"], batch_id):
            raise AppError(
                422,
                "IMPORT_DEPENDENTS",
                "Undo the dependent refund and fee batches before undoing these orders.",
            )
        repo.set_undone(conn, workspace, batch_id, actor)
        ensure_status_rule(conn, workspace, actor, "undone")
        _restate_orders(conn, workspace, store, ref, {r["order_id"] for r in rows}, rows, nonce)
        ingest(
            conn,
            ref,
            dom.cost_fees(rows, tz, cur, b8, reverse=True),
            cause="manual_edit",
            nonce=nonce,
        )
    elif b["report_type"] == "refunds":
        repo.set_undone(conn, workspace, batch_id, actor)
        ingest(
            conn,
            ref,
            dom.refund_facts(rows, tz, store["tax_basis"], cur, b8, reverse=True),
            cause="manual_edit",
            nonce=nonce,
        )
    elif b["report_type"] == "fees":
        repo.set_undone(conn, workspace, batch_id, actor)
        ingest(
            conn,
            ref,
            dom.marketplace_fees(rows, tz, cur, b8, reverse=True),
            cause="manual_edit",
            nonce=nonce,
        )
    else:
        repo.set_undone(conn, workspace, batch_id, actor)
    _sync_ad_days(conn, workspace, store, ref, dom.ad_dates(b["report_type"], rows), nonce)
    return {**b, "status": "undone"}


async def undo_batch(db, workspace, actor, trace_id, batch_id) -> dict:
    def run(conn):
        b = undo(conn, workspace, actor, batch_id)
        out = {
            "id": str(b["id"]),
            "store_id": str(b["store_id"]),
            "report_type": b["report_type"],
            "file_name": b["file_name"],
            "row_count": b["row_count"],
            "status": "undone",
        }
        return batch_id, out, out

    return await _audited(db, workspace, actor, trace_id, "marketplace_upload.undone", run)


# ---- fee coverage ---------------------------------------------------------------------------
async def confirm_fee_coverage(
    db, workspace, actor, trace_id, batch_id, note: str, acknowledged: bool
):
    if not acknowledged:
        raise AppError(
            400,
            "VALIDATION_ERROR",
            "Confirm that all applicable fees are uploaded, or verified as zero.",
        )

    def run(conn):
        b = repo.batch(conn, workspace, batch_id)
        if b is None or b["report_type"] != "orders" or b["status"] != "committed":
            raise AppError(422, "INVALID_STATE_TRANSITION", "Choose an active orders batch.")
        row = repo.insert_coverage(
            conn,
            {
                "batch": batch_id,
                "ws": workspace,
                "note": note.strip(),
                "user": actor,
                "fee_revision": repo.fee_revision(conn, workspace, b["store_id"]),
            },
        )
        out = {
            "batch_id": str(row["batch_id"]),
            "confirmed_at": row["confirmed_at"].isoformat(),
            "fee_revision": row["fee_revision"],
        }
        return batch_id, out, out

    return await _audited(db, workspace, actor, trace_id, "marketplace_upload.fee_coverage", run)
