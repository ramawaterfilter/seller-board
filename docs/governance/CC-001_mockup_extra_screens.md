# CC-001 — Mockup screens outside the v0.3 register

| Field | Value |
|---|---|
| Status | **Item 1 decided 2026-12-22 (Owner, chat request: build SCR-138). Items 2 and 3 still pending.** |
| Raised | 2026-12-14, replica plan M0 ([../knowledge-bank/REPLICA_PLAN.md](../knowledge-bank/REPLICA_PLAN.md)) |
| Work package | WP-30 (delivery leadership, change control) |
| Evidence | Mockup capture [../ux/mockup/](../ux/mockup/README.md), gap matrix [../ux/mockup_gap_matrix.md](../ux/mockup_gap_matrix.md) |
| Requested by | Owner (replica of the RAMA product workbench mockup, all screen groups) |

## Why a change request is needed

The Owner asked for a complete working replica of the RAMA product workbench mockup. Most mockup
screens map to existing in-scope screen IDs, but the mockup also contains screens that have no
ID in `engineering/scope_register.json`. SOW §27 requires a change request for any new SCR ID.
The agent does not edit the register (WP-30), so these screens are **not built** until the board
decides.

## Items

| Item | Mockup screen | What it does in the mockup | Proposed disposition | Notes for the board |
|---|---|---|---|---|
| 1 | MOCK-138 "Marketplace uploads" ([capture](../ux/mockup/MOCK-138.md)) | Manual Amazon / Walmart CSV/TSV upload of orders, refunds, fees and settlements: validate → commit, duplicate check, undo, import history, settlement reconciliation; uploaded facts feed the channel view SCR-090 and all reports | **Adopt** as a new screen under WP-23 / WP-38 as an interim manual path while API access (CON-01, Walmart) is unavailable | New ingestion mode for existing channels (no new channel). Needs: file templates per report type, fee-code mapping into `cost.channel_fee_map` (CALC-114), dedup against later API data (API supersedes upload per account × day), golden vectors for reconciliation. Hours re-estimate needed. |
| 2 | MOCK-139 "Shared storage & migration" ([capture](../ux/mockup/MOCK-139.md)) | Moves browser-local mockup records into shared storage; recovery copies | **Reject as a screen**; cover the need with existing SCR-115 (users) plus a permitted-data backup/export under WP-03 / WP-11 | Our app stores everything server-side (PostgreSQL), so browser migration has no purpose. Export of permitted data reuses report exports. |
| 3 | Product workbench: module catalogue, scenario lab, calculation workbench, module feedback ([catalogue](../ux/mockup/REVIEW-CATALOGUE.md), [scenarios](../ux/mockup/REVIEW-SCENARIOS.md), [calculations](../ux/mockup/REVIEW-CALCULATIONS.md), [feedback](../ux/mockup/REVIEW-FEEDBACK.md)) | Browse modules/functions/screens, run calculation fixtures interactively, record per-module feedback | **Decide**: either (a) adopt as an internal "product review" area (new SCR IDs, admin-only, no business data changes), or (b) keep in the mockup only | Calculation workbench must run the server engine against fixtures only (never edit `golden_vectors.json`). Feedback stores free text: needs a PII rule (no customer data). |

## Related build decisions (no change request needed; recorded for traceability)

- The mockup labels the compatibility P&L with the vendor's name. The app keeps the label
  **"Compat mode"** (P0 visual-parity rule).
- Mockup sign-in through ChatGPT and browser-local data are mockup artefacts. The app keeps its
  own login/MFA (SCR-001) and server-side storage.
- B2B IRN and e-way bill columns are kept as record-only reference fields; no generation or
  filing (WP-31 rules).
- ROAS / POAS / MER use ad spend from CSV import flagged ESTIMATE until WP-37 read connectors
  exist; no campaign analytics.

## Decision

| Item | Decision | Decided by | Date | Register change |
|---|---|---|---|---|
| 1 | Adopt as SCR-138 `/channels/uploads` under WP-23 / F-J06 (interim manual source until CON-01 / Walmart API). Tests marked REQ-186. | Owner (chat, "check SCR-138 and implement changes accordingly") | 2026-12-22 | `screens` += SCR-138; F-J06 `screens` += SCR-138 (register v0.3, no hours change yet) |
| 2 | pending | | | |
| 3 | pending | | | |
