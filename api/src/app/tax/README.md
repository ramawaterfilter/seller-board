# `tax` context

## Purpose
Owns the India GST masters the B2B documents use: effective-dated HSN rates (maker proposes, a
different user approves), per-entity tax settings, LUT references and the read-only CALC-102
compliance reminders. Records only: no IRN / e-invoice, e-way bill or GST return is generated
or filed. ⚠ Rates and thresholds are UNVERIFIED until CA sign-off.

Spec: `docs/05_Engineering_Specification.md` §7.4. Work package: WP-31.

## Owned schema and tables
Schema `tax`. Every business table carries `workspace_id`.

| Table | Purpose | Written by (module) | Mutability |
|---|---|---|---|
| `tax.hsn_rate` | GST rate per HSN code and date range; usable once a checker approved it | `repo/hsn_rates.py` | proposal, then approved once (no overlapping ranges) |
| `tax.entity_setting` | GST state / GSTIN, IRN, e-way bill, TDS 194Q, MSME and export settings per entity | `repo/entity_settings.py` | revisioned |
| `tax.lut` | Letter of Undertaking reference per entity and financial year | `repo/luts.py` | append-only |
| `tax.gst_state` | GST state codes (reference) | migration | read-only |

Also read by SQL in `repo/compliance.py`: `b2b.invoice`, `b2b.invoice_line`, `b2b.customer`,
`ws.legal_entity`. Seed proposals: `seed/hsn_rate_seed.csv`.

Migrations: `api/alembic/versions/0018_b2b_tax.py`, `0019_b2b_receivables_export.py`.

## Layout
| Layer | Modules | Notes |
|---|---|---|
| `domain/` | `gst.py` | pure Decimal logic: GSTIN check, supply type, GST split, rate resolution, compliance flags |
| `repo/` | `hsn_rates.py`, `entity_settings.py`, `luts.py`, `compliance.py` | all SQL for this context |
| `service/` | `masters.py` | validation, maker != checker, revision checks; sync functions run through `run_sync` |
| `api/` | `routes.py`, `schemas.py` | thin router |

Route handler names are the OpenAPI operationIds: do not rename them. Transactions and the
audit row come from `app.platform.http.records` (`run_read` / `run_write`).

## Endpoints
All under `/api/v1/tax`. Reads need `b2b.read`, writes `tax.master.write`, approval
`tax.master.approve`.

| Method | Path | Permission | Service call | Error codes |
|---|---|---|---|---|
| GET | `/masters` | read | `masters.list_rates`, `entity_settings`, `list_luts`; `app.b2b.service.masters.lookups` (series) | |
| POST | `/hsn-rates`, `/hsn-rates/seed` | write | `masters.propose_rate`, `load_seed` | `HSN_RATE_OVERLAP` |
| POST | `/hsn-rates/{rate_id}/approve` | approve | `masters.approve_rate` | `MAKER_CHECKER_VIOLATION`, `REVISION_CONFLICT`, `ALREADY_APPROVED` |
| PUT | `/entity-settings/{entity_id}` | write | `masters.put_entity_setting` | `GSTIN_INVALID`, `REVISION_CONFLICT` |
| POST | `/lut` | write | `masters.add_lut` | `VALIDATION_ERROR`, `LUT_EXISTS` |
| POST | `/doc-series` | write | `app.b2b.service.masters.create_series` | `DOC_NO_INVALID`, `DOC_SERIES_EXISTS` |
| GET | `/compliance-flags` | read | `masters.flags` | |

## Invariants
- A rate is used only after a different user approved it; no default rate ever (a B2B line
  without one is 422 `HSN_RATE_MISSING` at approval).
- Rates are effective-dated (`valid_from` / `valid_to`); ranges for one HSN never overlap.
- Compliance flags are reminders computed on read; nothing is generated or sent. An unknown
  AATO is reported as unknown, never assumed.
- GSTIN in audit `after` is omitted for entity settings.

## Register IDs implemented
| ID | Kind | Where | Test |
|---|---|---|---|
| CALC-094 | calculation | `domain/gst.py::gst_split` | GV-106, GV-107; `test_invariant_cgst_equals_sgst` |
| CALC-102 | calculation | `domain/gst.py::compliance_flags`, `service/masters.py::flags` | GV-115, GV-144 |
| REQ-113 | requirement | `api/routes.py`, `service/masters.py` | `api/tests/b2b/test_b2b_api.py` |

## Cross-context calls
| Direction | Other context | Through | Why |
|---|---|---|---|
| out | `b2b` | `app.b2b.service.masters` (`lookups`, `create_series`) | document series on the tax masters screen |
| in | `b2b` | `app.tax.service.masters` (`rates`, `valid_lut`), `app.tax.domain.gst` | rates, LUT and GST split for documents |

## Background jobs
None.

## Tests
- Unit and API: `api/tests/b2b/test_b2b_domain.py`, `api/tests/b2b/test_b2b_api.py`
- Golden vectors: `api/tests/golden/` (CALC-094, CALC-102)
- Layer rules: `api/tests/architecture/test_layers.py`
