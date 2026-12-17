# `ledger` context

## Purpose
The raw-first, append-only record of what happened: every fact (order, refund, fee, ad
spend day) is appended to `ing.raw_payload` with content-hash idempotency, then written to
the ledger with a `ledger.revision` row. Restatements are new revisions, never overwrites,
so every projection can be rebuilt from raw. Also seeds the deterministic synthetic demo
workspace (F-A07). It computes no profit; `profit` reads these tables.

Work package: WP-06.

## Owned schema and tables
Schema `ledger`. Every business table carries `workspace_id`.

| Table | Purpose | Written by (module) | Mutability |
|---|---|---|---|
| `ledger.order_header`, `ledger.order_line` | orders and their lines | `repo/orders.py` | restated under a new revision |
| `ledger.refund_event`, `ledger.fee_event` | refunds and fees | `repo/events.py` | append-only |
| `ledger.fee_taxonomy` | fee code -> P&L line; unknown codes 'unclassified' | `repo/events.py` (classified by `costing` via `service/records.py`) | revisioned |
| `ledger.fulfilment_tracking` | AWB -> order links learnt from courier files | `repo/orders.py` (called by `ingestion` via `service/records.py`) | insert-only |
| `ledger.revision` | lineage of every ledger write | `repo/revisions.py` | append-only |

Also written here: `ing.raw_receipt` / `ing.raw_payload` (`repo/raw.py`), `ads.ad_spend_day`
(`repo/events.py`), and the demo seed's `ws` / `ing` / `ads` / `cost` rows (`repo/demo.py`).

Migrations: `api/alembic/versions/0007_ledger_core.py`, `0009_fee_taxonomy_revision.py`.

## Layout
| Layer | Modules | Notes |
|---|---|---|
| `domain/` | `facts.py` | fact types, canonical body, validation; pure |
| `repo/` | `raw.py`, `revisions.py`, `orders.py`, `events.py`, `demo.py` | all SQL for this context |
| `service/` | `writer.py` (`ingest`, `write_order`, `write_refund`), `demo_seed.py` (`seed_demo`), `records.py` (`classify_fee`, `remember_awb`) | callers own the transaction |

No HTTP endpoints.

## Invariants
- Raw first: a fact reaches the ledger only after its raw payload is appended; identical
  content is skipped (`test_invariant_ingest_idempotent`).
- Revisions, never overwrites; `ledger.revision` and fee events are append-only.
- A channel SKU without a mapping stays unmapped (SKU_UNMAPPED), never guessed.
- Unknown fee codes become 'unclassified' and stay in totals (GV-011).
- API ad spend supersedes CSV spend for the same account x day, never the reverse.
- Demo data uses synthetic identifiers only and integer minor units (no floats).

## Register IDs implemented
| ID | Kind | Where | Test |
|---|---|---|---|
| GV-011 | golden vector | `service/writer.py::taxonomy_id` | `api/tests/ledger/test_ledger_writer_db.py` |
| GV-018 | golden vector | demo seed (late COGS batch) | `test_ledger_writer_db.py` |
| CON-05 | connector | demo seed's disconnected Shopify connectors | `test_ledger_writer_db.py` |

## Cross-context calls
| Direction | Other context | Through | Why |
|---|---|---|---|
| in | `ingestion` | `app.ledger.domain.facts`, `app.ledger.service.writer` | Shopify normalize writes facts |
| in | tests, `scripts/seed_demo_ledger.py` | `app.ledger.service.demo_seed.seed_demo` | demo workspace |

## Background jobs
None here; the sync worker (ingestion) calls the writer.

## Tests
- `api/tests/ledger/test_ledger_facts.py`, `api/tests/ledger/test_ledger_writer_db.py`
