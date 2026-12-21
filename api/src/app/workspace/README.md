# `workspace` context

## Purpose
Owns identity and tenancy: sign-in with MFA, sessions and CSRF tokens, the product x market
permission scopes behind every guard, user invitations and grants, and the workspace, store,
legal-entity and brand settings. It does not hold business figures; the HTTP guards that use it
live in `app/platform/http/deps.py`.

Work packages: WP-03 / WP-04 (foundations, entity model).

## Owned schema and tables
Schema `ws`. Every business table carries `workspace_id` (identity tables `ws."user"`,
`ws.session`, `ws.auth_challenge`, `ws.mfa_secret` are global by design).

| Table | Purpose | Written by (module) | Mutability |
|---|---|---|---|
| `ws."user"` | identity, password hash, lockout counters, status | `repo/users.py` | mutable, revisioned status |
| `ws.session` | session by token hash (7 days, 12 h idle) | `repo/sessions.py` | revoked, never deleted |
| `ws.auth_challenge`, `ws.mfa_secret` | pending MFA step, enrolled TOTP | `repo/challenges.py` | consumed once |
| `ws.permission_scope`, `ws.role` | grants (function x product x market) | `repo/grants.py` | replaced per user, audited |
| `ws.invitation` | invitation by token hash | `repo/invitations.py` | revisioned |
| `ws.workspace` | settings (currency, timezone, periods, retention) | `repo/settings.py` | revisioned |
| `ws.store`, `ws.legal_entity`, `ws.brand` | stores and their entity and brand links | `repo/stores.py`, `repo/entities.py` | revisioned |

Migrations: `api/alembic/versions/0001_foundation.py`, `0002_authentication.py`,
`0004_user_invitations.py`, `0005_workspace_settings.py`, `0006_entity_directory.py`,
`0008_store_tax_basis.py`.

## Layout
| Layer | Modules | Notes |
|---|---|---|
| `domain/` | none | no pure calculations here |
| `repo/` | `access.py`, `sessions.py`, `users.py`, `challenges.py`, `grants.py`, `invitations.py`, `settings.py`, `stores.py`, `entities.py` | all SQL for this context |
| `service/` | `auth.py`, `session.py`, `rbac.py`, `account.py`, `users.py`, `settings.py`, `auth_secrets.py`, `totp.py`, `email_otp.py` | transactions, checks, audit |
| `api/` | `auth.py`, `users.py`, `settings.py`, `schemas.py`, `deps.py` (B1 shim) | thin routers |

Route handler names are the OpenAPI operationIds: do not rename them. `api/schemas.py` pins
`SettingsBody.__module__` so its module-qualified OpenAPI schema name stays stable.

## Endpoints
All under `/api/v1`. "member" = `selected_workspace` (404 when not a member).

| Method | Path | Permission | Service call | Error codes |
|---|---|---|---|---|
| POST | `/auth/login` | none (origin + rate limit) | `AuthService.login` | `INVALID_CREDENTIALS`, `MFA_NOT_ENROLLED`, `OTP_DELIVERY_UNAVAILABLE`, `AUTH_COOLDOWN` |
| POST | `/auth/mfa/verify` | none (origin + rate limit) | `AuthService.verify` | `INVALID_MFA_CODE` |
| GET | `/me` | session | `account.workspaces` | `AUTH_REQUIRED` |
| GET | `/auth/permissions` | member | `account.grants` | `NOT_FOUND` |
| POST | `/auth/logout` | session + CSRF | `account.logout` | `CSRF_REJECTED` |
| GET | `/users`, `/invitations` | `users.manage` | `users.list_users`, `users.list_invitations` | |
| POST | `/invitations`, `/invitations/{id}/revoke` | `users.manage` | `users.create_invitation`, `users.revoke_invitation` | `ALREADY_A_MEMBER`, `INVITATION_PENDING`, `NOT_FOUND` |
| POST | `/invitations/accept` | invitation token | `users.accept_invitation` | `WEAK_PASSWORD`, `INVITATION_UNAVAILABLE` |
| PUT | `/users/{id}/grants` | `users.manage` | `users.replace_grants` | `MAKER_CHECKER_VIOLATION`, `LAST_ADMIN_REQUIRED`, `UNKNOWN_FUNCTION_CODE` |
| PATCH | `/users/{id}` | `users.manage` | `users.set_user_status` | `SELF_DEACTIVATION_FORBIDDEN` |
| DELETE | `/users/{id}/membership` | `users.manage` | `users.remove_membership` | `SELF_REMOVAL_FORBIDDEN`, `LAST_ADMIN_REQUIRED` |
| GET | `/functions` | session | `users.FUNCTION_CODES` | |
| GET, PATCH | `/workspace/settings` | member / `users.manage` | `settings.get_settings`, `settings.update_settings` | `NO_CHANGES`, `REVISION_CONFLICT` |
| GET, POST, PATCH | `/stores[/{id}]` | member / `users.manage` | `settings.*_store(s)` | `STORE_EXISTS`, `REVISION_CONFLICT` |
| GET, POST, PATCH | `/legal-entities[/{id}]` | member / `users.manage` | `settings.*_legal_entit*` | `ENTITY_EXISTS`, `REVISION_CONFLICT` |
| GET, POST, PATCH | `/brands[/{id}]` | member / `users.manage` | `settings.*_brand(s)` | `BRAND_EXISTS`, `REVISION_CONFLICT` |

## Invariants
- Tokens, OTP codes and invitation tokens are stored only as hashes; failures return the same
  401 whether or not the account exists (dummy hash), and lockout counters and audit rows commit.
- A permission needs function, product and market on one unexpired grant of an active user
  (`repo/access.py::has_grant`); out-of-scope reads are 404.
- Approve functions are never self-granted (403 `MAKER_CHECKER_VIOLATION`); at least one active
  administrator remains (409 `LAST_ADMIN_REQUIRED`).
- Every settings write is revision-checked (409 `REVISION_CONFLICT`) and appends
  `platform.audit_log` in the same transaction. Dynamic `UPDATE` columns come only from fixed
  field allow-lists in `service/settings.py`.

## Register IDs implemented
| ID | Kind | Where | Test |
|---|---|---|---|
| REQ-001 | requirement | `service/auth.py`, `service/session.py` | `api/tests/platform/test_auth.py`, `test_auth_crypto.py`, `test_local_auth_helper.py` |
| REQ-006 | requirement | `service/rbac.py`, `service/users.py` (F-A06, SCR-115) | `test_auth.py`, `test_users.py`, `test_database.py` |
| REQ-007 | requirement | demo read-only guard (`repo/access.py::demo_mode`) | `test_auth.py` |
| REQ-003, REQ-004 | requirement | `service/settings.py` | `test_workspace_settings.py` |
| REQ-008, REQ-040 | requirement | `api/schemas.py` (retention, store tax basis) | `test_help_settings.py` |

## Cross-context calls
| Direction | Other context | Through | Why |
|---|---|---|---|
| in | `platform` | `app.workspace.service.auth`, `.rbac`, `.session`, `.auth_secrets` | HTTP guards |
| in | `b2b`, `ingestion` | `app.workspace.service.rbac.permitted` | in-handler permission checks |
| out | `platform` | `app.platform.audit.append_audit`, `app.platform.http.deps` | audit, HTTP guards |

## Background jobs
None.

## Tests
- Unit and API: `api/tests/platform/` (auth, users, settings, database RLS)
- Layer rules: `api/tests/architecture/test_layers.py`
