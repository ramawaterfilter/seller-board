# `<context>` context

Copy to `api/src/app/<context>/README.md` and fill every `<...>`. Use real register IDs only;
`engineering/check_register.py` scans this repo's docs and fails on unknown IDs. Keep it short:
it is a map for the next developer, the register and spec stay authoritative.

## Purpose
<One or two sentences: what this context owns and decides. What it deliberately does not do.>

Spec: `docs/05_Engineering_Specification.md` <section>. Work packages: <WP ids>.

## Owned schema and tables
Schema `<schema>`. Every business table carries `workspace_id`.

| Table | Purpose | Written by (module) | Mutability |
|---|---|---|---|
| `<schema>.<table>` | <what one row is> | `repo/<module>.py` | <append-only / revisioned / mutable / immutable once posted> |

Migrations: `api/alembic/versions/<NNNN_slug>.py`.

## Layout
| Layer | Modules | Notes |
|---|---|---|
| `domain/` | `<module>.py` | pure Decimal logic, no I/O |
| `repo/` | `<aggregate>.py` | all SQL for this context |
| `service/` | `<use_case>.py` | transactions, audit, cross-context calls |
| `api/` | `<resource>.py`, `schemas.py` | thin routers |

## Endpoints
| Method | Path | Permission | Service call | Error codes |
|---|---|---|---|---|
| `<GET>` | `/api/v1/<path>` | `<permission>` | `service.<module>.<function>` | `<CODE>` |

## Invariants
- <Rule the code must never break, e.g. "closed periods are immutable"; name the enforcing module or DB constraint.>
- <Money, sign, null and timezone rules that apply specifically here.>

## Register IDs implemented
| ID | Kind | Where | Test |
|---|---|---|---|
| `<CALC id>` | calculation | `domain/<module>.py::<function>` | `api/tests/<context>/<test>.py` |
| `<REQ id>` | requirement | `<module>` | `<test>` |
| `<GV id>` | golden vector | via `<CALC id>` | `api/tests/golden/test_vectors.py` |

## Cross-context calls
| Direction | Other context | Through | Why |
|---|---|---|---|
| out | `<context>` | `app.<context>.service.<module>` | <reason> |
| in | `<context>` | `app.<this>.service.<module>` or read-only view `<schema>.<view>` | <reason> |

Only `service` (or pure `domain`) of another context may be imported; enforced by
`api/tests/architecture/test_layers.py`.

## Background jobs
<arq task / scheduler entry, trigger, idempotency key; or "none".>

## Tests
- Unit and API: `api/tests/<context>/`
- Golden vectors: `api/tests/golden/` (<CALC ids>)
- Security / invariants: `<test_invariant_name>`
- LLDs for this context's critical flows: `docs/lld/<flow>.md`
