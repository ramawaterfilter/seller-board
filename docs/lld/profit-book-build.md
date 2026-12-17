# LLD: `profit book build` (report request -> figures)

Written from the code at the commit below: every box names a module and function that was
opened. Spec: `docs/05_Engineering_Specification.md` §6.2 (profit endpoints) and §3.10
(compat P&L and reconciliation); money rules `.claude/rules/money.md`.

| | |
|---|---|
| Trigger | HTTP `GET /api/v1/profit/summary`, `/profit/tiles`, `/profit/pnl`, `/profit/products` (also `/profit/regions`, `/profit/order-items`, `/profit/trends` and `/explain/{metric}`, which build the same book) |
| Contexts | `profit` (owner); reads `ws`, `ledger`, `cost`, `ads`, `ing`, and `b2b` only through `b2b.v_posted_sales_fact`; `platform` (HTTP deps, `Filters`, wire format) |
| Register IDs | CALC-002, CALC-004, CALC-005, CALC-009, CALC-010, CALC-011, CALC-013, CALC-014, CALC-020, CALC-021, CALC-022, CALC-023, CALC-024, CALC-026, CALC-045, CALC-050, CALC-051, CALC-052, CALC-077, CALC-079, CALC-082, CALC-090, CALC-091, CALC-095, CALC-096, CALC-099, CALC-100, CALC-101, CALC-104, CALC-105, CALC-108, CALC-111; GV-011, GV-017, GV-018, GV-074, GV-114, GV-117, GV-135, GV-137, GV-149; REQ-013, REQ-014, REQ-015, REQ-016, REQ-031, REQ-079, REQ-081, REQ-118, REQ-178; SCR-129 (lineage drawer) |
| Last verified against code | `9eb3efa`, 2026-12-16; tests and fixes 2026-12-17 |

All paths below are relative to `api/src/app/`.

## 1. Module call graph
```
profit/api/routes.py::summary | tiles | pnl_table | product_rows
  (Depends: platform/http/report_query.py::Filters.__init__  -> 400 VALIDATION_ERROR on bad input
            platform/http/deps.py::current_user               -> 401 AUTH_REQUIRED
            platform/http/deps.py::selected_workspace         -> 404 NOT_FOUND if not a member)
  -> profit/api/common.py::run
       -> platform/database.py::Database.transaction   (set_config('app.workspace_id'), one read txn)
       -> profit/service/views.py::summary | tiles | pnl_table | product_rows
            -> views.py::context_of
                 -> profit/service/report.py::context
                      -> profit/repo/read.py::workspace_settings        (reporting_currency, timezone)
                      -> profit/repo/read.py::visible_stores            (ws.permission_scope: profit.read x market)
                      -> profit/service/report.py::scope_stores         (entity / channel / store; group_view)
                      -> profit/service/periods.py::today_in            (store tz if one store, else workspace tz)
            -> views.py::period_range
                 -> report.py::first_day -> repo/read.py::first_order_day, repo/b2b.py::first_day
                 -> periods.py::resolve_period                         (today | yesterday | mtd | last_month | all | custom)
            -> profit/service/book.py::build_book                       (skipped when no stores in scope)
                 -> repo/read.py::rates -> profit/service/fx.py::Fx.__init__
                 -> repo/read.py::variant_labels
                 -> book.py::build_book.convert -> fx.py::Fx.rate -> profit/domain/calcs.py::fx   (CALC-026)
                 -> repo/read.py::line_aggregates      (sales, tax, units, period-method COGS; NOT EXCLUDED)
                 -> repo/read.py::refund_aggregates    (CALC-082 booking day, CALC-009 COGS restore; NOT EXCLUDED, NOT FREE_ITEM_REMOVAL)
                 -> repo/read.py::fee_aggregates       (pnl_line or 'unclassified'; NOT COSTS_DROPPED)
                 -> repo/read.py::spend_aggregates     (ads.ad_spend_day; csv_upload -> estimate)
                 -> repo/read.py::order_counts
                 -> book.py::add_b2b -> repo/b2b.py::b2b_aggregates, b2b_doc_counts  (b2b.v_posted_sales_fact)
                 -> profit/service/fulfilment.py::courier_actuals <- repo/read.py::courier_actuals
                 -> fulfilment.py::add_fulfilment -> repo/read.py::fulfilment_profiles, payment_fee_rules, order_cost_lines
                      -> calcs.py::effective_profile, mixed_order_shipping, pick_pack, payment_fee_estimate
                 -> fulfilment.py::add_returns -> repo/read.py::return_cost_profiles, return_lines, order_cost_lines
                      -> calcs.py::return_costs
                 -> fulfilment.py::add_courier_unallocated -> repo/read.py::courier_unallocated, courier_held
                 -> book.py::add_expenses -> repo/read.py::expenses, active_store_ids, daily_store_sales
                      -> calcs.py::recognized_on, allocate, variable_expense
            -> profit/service/cells.py::total | periods.py::tiles | periods.py::by_period | report.py::products
            -> periods.py::compare_range -> book.py::build_book (second book, /pnl compare only)
            -> profit/domain/pnl.py::compat_lines | cm_lines | metrics | same_at_storage_precision
                 -> calcs.py::gross_profit, net_profit_chain, total, ratio, roi, roas, poas, tacos, aov, units_ratio
            -> views.py::metrics_out -> calcs.py::run_rate (forecast tile, CALC-045)
                 -> platform/http/report_query.py::money, ratio   (4 dp HALF_EVEN; money null on FX_MISSING)
            -> views.py::envelope -> profit/service/projections.py::data_as_of (repo/read.py::data_as_of)

profit/api/explain.py::explain_metric           (lineage drawer, SCR-129)
  -> profit/service/explain.py::drawer
       -> views.py::context_of, period_range ; report.build_book ; report.total
       -> explain.py::values, inputs, flags_of, same -> pnl.py::compat_lines, cm_lines, metrics
       -> platform help catalogue: app.platform.help::calculation
       -> profit/repo/lineage.py::sources       (row counts with the same EXCLUDED / COSTS_DROPPED predicates)
```

## 2. Sequence (happy path and failure branches)
```mermaid
sequenceDiagram
    participant C as Caller
    participant A as profit/api/routes
    participant V as service/views
    participant RP as service/report.context
    participant B as service/book.build_book
    participant FX as service/fx.Fx
    participant R as repo/read + repo/b2b
    participant D as domain/pnl + calcs
    participant DB as Postgres
    C->>A: GET /profit/summary?entity&channel&store&period&from&to&currency
    A->>A: Filters.__init__ (400 VALIDATION_ERROR), current_user (401), selected_workspace (404)
    A->>V: run(): one read transaction, app.workspace_id set
    V->>RP: context(entity, channel, store, currency)
    RP->>R: workspace_settings, visible_stores (permission_scope profit.read x market)
    R->>DB: SELECT ws.store / ws.permission_scope
    RP-->>V: stores, currency (or reporting currency), today_in(tz)
    V->>V: period_range -> resolve_period(key, today, first_day)
    alt no stores in scope (filter or market scope)
        V-->>A: book = None; metrics of empty Components; stores [], data_as_of null
        A-->>C: 200 (empty scope is absent, never 403)
    else stores in scope
        V->>B: build_book(stores, start, end, currency)
        B->>R: rates, line/refund/fee/spend aggregates, order_counts, b2b, courier, profiles, expenses
        R->>DB: SELECT per store x local day x variant (EXCLUDED / COSTS_DROPPED / FREE_ITEM_REMOVAL predicates)
        loop every amount
            B->>FX: rate(source, currency, day)
            alt rate found (direct, inverse or one pivot)
                FX-->>B: (rate, [currency_rate ids]) -> book.lineage
                B->>D: calcs.fx(amount, rate)
            else FX rate missing
                FX-->>B: None
                B->>B: flag FX_MISSING on the cell, placeholder 0 (never shown)
            end
            alt COGS missing (no cost_batch with receipt_date <= day)
                B->>B: cell cogs = None (Components.__add__ keeps None)
            end
        end
        B-->>V: Book(cells, lineage, configured)
        V->>D: total(cells) -> pnl.metrics(): compat_lines, cm_lines, ratios of sums
        D-->>V: values + flags (COGS_MISSING, PL_MODE_MISMATCH, ...)
        alt FX_MISSING in flags
            V-->>A: every money field null (report_query.money), status incomplete
        else COGS_MISSING
            V-->>A: cogs / gross_profit / net_profit / roi null, status incomplete; sales still shown
        else complete
            V-->>A: money {amount 4 dp, currency}, ratios 4 dp or null, fx_rate_ids
        end
        A-->>C: 200 JSON
    end
```
No retry: the flow is a single read transaction; a database error surfaces as 500
`INTERNAL_ERROR` with the generic message (`app/errors.py`).

## 3. State machine
Stateless request: the profit book is recomputed from the ledger on every call and nothing is
persisted (`profit.target` / `profit.target_lock` belong to the targets flow, not this one).
The only lifecycle is that of a cell's flags:

```
cell created --convert() without rate--> FX_MISSING
cell created --cost lookup empty--> cogs None
cells --Components.__add__--> flags unioned, any None stays None
total --pnl.metrics--> + COGS_MISSING / SHIPPING_COST_MISSING / PICK_PACK_MISSING / RETURN_COST_MISSING / UNCLASSIFIED_FEE / PL_MODE_MISMATCH
metrics --report_query.money--> money null when value None or FX_MISSING; status incomplete
```
| From | Event | Guard | To | Side effects (tables, audit) |
|---|---|---|---|---|
| amount | `build_book.convert` | `Fx.rate` returns None | cell flag `FX_MISSING`, placeholder 0 | none |
| amount | `build_book.convert` | rate found | converted Decimal | rate ids added to `Book.lineage` |
| sale line | `line_aggregates` row | `cogs_missing` > 0 or cost null | `cogs = None` | none |
| order cost | `add_fulfilment` / `add_returns` | profiles exist but none effective for the order | `shipping_costs` / `pick_pack` / `return_costs = None` | none |
| order cost | `add_fulfilment` / `add_returns` | estimate used | `FULFILMENT_ESTIMATE` / `PAYMENT_FEE_ESTIMATE` | none |
| totals | `pnl.metrics` | flag in INCOMPLETE set | `status = "incomplete"` | none |

Terminal states: the response. States that can never be left: none (nothing is stored).

## 4. Data touched
All reads, in the single transaction opened by `profit/api/common.py::run`; every query filters
`workspace_id` (and the caller's visible store ids).

| Table | Read / write | Key / idempotency | Lock or isolation |
|---|---|---|---|
| `ws.workspace`, `ws.store`, `ws.legal_entity`, `ws.channel` | R | `workspace_id`, store id | read transaction, no locks |
| `ws.permission_scope`, `ws."user"` | R | user x function `profit.read` x market scope | same |
| `ws.period` | R | `ws.posted_day(workspace, store, local day, recorded_at)` per ledger row | same |
| `ledger.order_restatement` | R | order id; posted on the store's first open month (REQ-174) | same |
| `ws.currency_rate` | R | id (returned as `fx_rate_ids` lineage) | same |
| `ledger.order_header`, `ledger.order_line` | R | order id; store-local day | same |
| `ledger.refund_event`, `ledger.fee_event`, `ledger.fee_taxonomy` | R | event id | same |
| `cost.cost_batch` | R | latest `receipt_date <= day`, store-specific first | same |
| `cost.order_inclusion_rule` | R | rule type status / channel / tag (CALC-090) | same |
| `cost.product`, `cost.product_variant` | R | variant id (labels, recovery %) | same |
| `cost.expense`, `cost.fulfilment_profile`, `cost.payment_fee_rule`, `cost.return_cost_profile`, `cost.return_surcharge` | R | `deleted_at IS NULL`, effective dates | same |
| `ads.ad_spend_day` | R | store x day x currency | same |
| `ing.courier_charge`, `ing.courier_invoice` | R | matched order; invoice footing | same |
| `ing.raw_payload`, `ing.connector` | R | `max(received_at)` for `data_as_of` | same |
| `b2b.v_posted_sales_fact`, `b2b.v_channel_order_exclusion` | R | doc id; external ref (CALC-100) | same |

No writes, no audit rows.

## 5. Edge cases found in code
| Case | Where handled (module:function) | Behaviour |
|---|---|---|
| No stores in scope (filter or market scope) | `service/views.py::summary` (and `tiles`, `pnl_table`, `product_rows`) | `book = None`; empty `stores`, `data_as_of` null, zero counts; 200, never 403 |
| Store outside the caller's market scope | `repo/read.py::visible_stores` | absent from the result (fail closed for product-scoped grants) |
| FX rate missing | `service/book.py::build_book.convert`, `platform/http/report_query.py::money` | `FX_MISSING` flag, placeholder 0 internally; every money field null on the wire (CALC-026) |
| FX direct / inverse / one pivot | `service/fx.py::Fx.rate` | latest rate on or before the day; workspace rates win ties over shared ones |
| COGS missing | `repo/read.py::line_aggregates`, `service/book.py::build_book`, `domain/pnl.py::metrics` | `cogs = None`, gross / net profit and ROI null, `COGS_MISSING`, status incomplete (GV-018) |
| COGS lookup date | `repo/read.py::line_aggregates` (lateral on `cost.cost_batch`) | batch with `receipt_date <=` the order's store-local day, store-specific before multi-channel (CALC-005) |
| Refund COGS unknown | `repo/read.py::refund_aggregates`, `book.py::build_book` | `cogs_unknown` -> `cogs = None`; otherwise restored COGS negated (CALC-009) |
| Refund single count | `domain/pnl.py::sales` | refunded principal deducted once, in Sales; CM net sales derive from the same `sales()` (CALC-002 / CALC-004) |
| Free-item removal (zero-money refund on a zero-priced line) | `repo/read.py::FREE_ITEM_REMOVAL` in `refund_aggregates`, `return_lines` | not a returned unit, no return cost; stays in the ledger (REQ-031). A paid item returned with no money still counts |
| Excluded orders (inclusion rule, courier RTO, B2B duplicate) | `repo/read.py::EXCLUDED` in `line_aggregates`, `order_counts`, `refund_aggregates`, `daily_store_sales` | sale, tax, COGS, refunds and order count leave (CALC-090, CALC-104, CALC-100) |
| Excluded orders keep costs | `repo/read.py::COSTS_DROPPED` in `fee_aggregates`, `order_cost_lines`, `courier_actuals`, `return_lines` | costs dropped only when a rule matches without `retain_costs`; RTO orders always keep costs |
| Actual vs estimate | `service/fulfilment.py::add_fulfilment`, `add_returns` | matched courier charge replaces the shipping / return estimate of its order, never both (CALC-105, GV-117); payment-fee estimate only when no actual fee (CALC-022) |
| Profiles exist but none covers an order | `domain/calcs.py::effective_profile` -> `fulfilment.py::add_fulfilment` / `add_returns` | value None -> `SHIPPING_COST_MISSING` / `PICK_PACK_MISSING` / `RETURN_COST_MISSING` (GV-137 precedence) |
| Unmatched courier cost | `fulfilment.py::add_courier_unallocated` | store-level shipping cost on the invoice day, `COURIER_UNMATCHED`; held invoices only flag `COURIER_INVOICE_UNBALANCED` |
| Unknown fee code | `repo/read.py::fee_aggregates` (`coalesce(pnl_line,'unclassified')`), `pnl.py::metrics` | stays in totals as Unclassified, `UNCLASSIFIED_FEE` (GV-011) |
| CSV ad spend | `book.py::build_book` (spend loop) | `AD_SPEND_ESTIMATE` flag (CALC-079) |
| B2B intercompany | `report.py::scope_stores` (`group_view`), `repo/b2b.py::b2b_aggregates` | eliminated only in the consolidated view (CALC-101, GV-114) |
| B2B free-of-charge units | `book.py::add_b2b` | variable expense at cost, never Sales or COGS; unknown cost -> 0 with `COGS_MISSING` (CALC-095 / CALC-096) |
| Workspace-wide indirect expense on a day without sales | `book.py::add_expenses` | equal split across active stores; otherwise sales-share split with exact conservation (CALC-023, CALC-024) |
| Zero or unknown denominator | `domain/calcs.py::ratio`, `roi`, `aov`, `units_ratio`, `change` | null, never 0 (GV-017 ratios of sums) |
| Compat vs CM net profit | `domain/pnl.py::same_at_storage_precision`, `metrics` | compared at 4 dp; mismatch flags `PL_MODE_MISMATCH` (GV-074) |
| Timezone day boundaries | `repo/read.py::LOCAL_DAY`, `service/periods.py::today_in`, `report.py::context` | every timestamp bucketed on `(ts AT TIME ZONE store.timezone)::date`; Today / MTD from the single store's tz, else the workspace tz |
| Refund booking day | `repo/read.py::refund_aggregates` | refund date or, by store setting, order date (CALC-082) |
| Daily P&L too long | `service/views.py::pnl_table` | more than 93 days at `grain=day` -> 400 `VALIDATION_ERROR` |
| YoY on 29 Feb | `service/periods.py::compare_range` | maps to 28 Feb (REQ-118) |
| Closed periods (REQ-174, CALC-024, GV-025) | `repo/read.py::ORDER_DAY`, `REFUND_DAY`, `RETURN_DAY`, `FEE_DAY`, `RESTATED_DAY` -> SQL `ws.posted_day(ws, store, day, recorded_at)` (migration 0031) | months close per store (owner decision 2026-12-17; a workspace-level row counts for every store). An order / refund / fee recorded after its store's month was closed is bucketed on the first day of the store's earliest month open when it was recorded; COGS still looks up the store-local day. A restated order of a closed month keeps its frozen lines; `line_aggregates` adds its signed differences from `ledger.order_restatement` (no extra order count) on the store's first open month. Cost batches, expenses, profiles, payment-fee rules, inclusion rules, fee taxonomy, FX rates and store P&L settings that would change a closed month are refused (422 `PERIOD_CLOSED`, month and store in details); anything else is caught by `close_hash` drift (`CLOSED_PERIOD_DRIFT`) |

## 6. Errors
| Code | Status | When |
|---|---|---|
| `VALIDATION_ERROR` | 400 | `Filters.__init__`: unknown `period`, `currency` not `[A-Z]{3}`, `custom` without `from <= to`; `views.pnl_table`: daily grain over 93 days; `routes.trends`: unknown metric; FastAPI request validation (`app/errors.py`) |
| `AUTH_REQUIRED` | 401 | `workspace/service/session.py::authenticated_user`: no or invalid session |
| `NOT_FOUND` | 404 | `deps.selected_workspace`: caller not a member; `api/explain.py::explain_metric`: unknown metric |
| `INTERNAL_ERROR` | 500 | unhandled exception; generic message only |

Validation answers 400 `VALIDATION_ERROR` as `.claude/rules/errors.md` maps it (since 2026-12-17;
asserted by `test_errors_use_the_envelope`).

## 7. Tests that cover it
| Test | Covers |
|---|---|
| `api/tests/profit/test_profit_api.py::test_consolidated_summary_is_complete_with_fx_lineage` | full book, `fx_rate_ids` lineage (REQ-079) |
| `api/tests/profit/test_profit_api.py::test_consolidated_equals_sum_of_stores` | scope: consolidated = sum of stores |
| `api/tests/profit/test_profit_api.py::test_compat_and_cm_net_profit_match_and_months_are_columns` | compat == CM, `by_period` columns |
| `api/tests/profit/test_profit_api.py::test_product_rows_reconcile_to_the_total` | `report.products` allocation and Unallocated row |
| `api/tests/profit/test_profit_api.py::test_missing_cogs_is_null_and_incomplete_never_zero` | COGS missing branch |
| `api/tests/profit/test_profit_api.py::test_missing_fx_rate_nulls_money` | FX missing branch |
| `api/tests/profit/test_profit_api.py::test_market_scope_limits_stores` | no stores in scope / market scope |
| `api/tests/profit/test_profit_api.py::test_tiles_shape_and_forecast_is_an_estimate` | `periods.tiles`, CALC-045 forecast |
| `api/tests/profit/test_profit_api.py::test_errors_use_the_envelope` | 422 / 401 envelope |
| `api/tests/profit/test_profit_api.py::test_regions_reconcile_to_the_total` | region grain (REQ-015) |
| `api/tests/profit/test_profit_api.py::test_order_items_sum_to_the_total_search_and_paging` | order grain (REQ-016) |
| `api/tests/profit/test_profit_api.py::test_trends_months_totals_and_previous_period` | REQ-014, REQ-118 |
| `api/tests/profit/test_profit_api.py::test_pnl_compare_with_previous_period` | `compare_range`, second book (REQ-013) |
| `api/tests/profit/test_profit_domain.py::test_invariant_compat_equals_cm_net_profit` | GV-074 identity |
| `api/tests/profit/test_profit_domain.py::test_invariant_null_propagation` | None stays None |
| `api/tests/profit/test_profit_domain.py::test_invariant_ratio_of_sums` | GV-017 |
| `api/tests/profit/test_profit_domain.py::test_invariant_allocation_conservation` | `calcs.allocate` (CALC-023) |
| `api/tests/profit/test_profit_domain.py::test_zero_denominators_are_null_not_zero` | zero denominators |
| `api/tests/profit/test_profit_domain.py::test_exclusive_store_sales_include_tax_but_net_sales_do_not` | tax-exclusive stores |
| `api/tests/profit/test_profit_domain.py::test_fx_paths`, `test_fx_missing_rate_is_none`, `test_fx_round_trip_is_identity_within_precision` | `Fx.rate` |
| `api/tests/profit/test_profit_domain.py::test_periods_are_resolved_server_side`, `test_tiles_compare_same_elapsed_days_and_forecast_scales` | `resolve_period`, `tiles` (CALC-108) |
| `api/tests/profit/test_profit_domain.py::test_fx_converted_amounts_do_not_raise_a_false_mode_mismatch` | `same_at_storage_precision` |
| `api/tests/profit/test_profit_domain.py::test_recognition_schedule`, `test_expense_lines_and_advertising_composition` | CALC-024 / CALC-079 expenses |
| `api/tests/profit/test_free_item_removal.py::test_free_item_removal_is_not_a_returned_unit`, `test_the_free_removal_stays_in_the_ledger` | `FREE_ITEM_REMOVAL` (REQ-031) |
| `api/tests/profit/test_explain.py::test_net_profit_compat_lineage_matches_pnl_and_reconciles`, `test_missing_cogs_nulls_net_profit_and_reconciliation`, `test_gross_profit_inputs_are_the_compat_stack_in_order`, `test_cm_net_profit_chain_equals_compat`, `test_leaf_ratio_and_count_metrics`, `test_unknown_metric_is_404_envelope`, `test_store_filter_changes_source_counts` | lineage drawer (REQ-081, REQ-178) |
| `api/tests/costing/test_order_rules_api.py::test_tag_rule_excludes_sales_but_retains_costs`, `test_rto_rule_excludes_sale_and_costs_return_leg`, `test_return_processing_and_country_surcharge` | `EXCLUDED` / `COSTS_DROPPED` / `RTO` through `/profit/summary` and `/profit/pnl` (CALC-090, CALC-104, CALC-077) |
| `api/tests/ingestion/test_courier_api.py::test_actual_replaces_estimate_and_rto_and_unmatched`, `test_unbalanced_invoice_is_held_duplicates_and_pii`, `test_actuals_without_profiles_are_partial_not_unknown` | courier actuals vs estimates, `COURIER_UNMATCHED`, held invoices, `COURIER_PARTIAL` (CALC-105) |
| `api/tests/golden/test_vectors.py::test_golden_vector` (GV-011, GV-017, GV-018, GV-074, GV-114, GV-117, GV-135, GV-137, GV-149 among others), `test_in_scope_vector_count`, `test_invariant_compat_equals_cm_net_profit` | domain calcs; 111 passed / 33 xfailed at HEAD (as reported for `9eb3efa`; not re-run for this document) |

Gaps closed 2026-12-16/17:
- FX_MISSING ratios: `test_profit_api.py::test_missing_fx_rate_nulls_money`,
  `test_missing_fx_rate_nulls_the_tile_change`, and
  `test_explain.py::test_missing_fx_rate_nulls_money_ratios_in_the_drawer`.
- Lineage free-item refunds: `test_free_item_removal.py::test_lineage_sources_do_not_count_the_free_removal`.
- Expense allocation with a missing FX rate: `test_expense_allocation_fx.py`.
- B2B free-of-charge units with unknown cost (`test_book_gaps.py`):
  - `test_b2b_foc_with_unknown_cost_is_flagged_cogs_missing`
  - `test_b2b_foc_with_unknown_cost_is_null_on_the_wire_never_zero`
  - These found a bug: the cost went out as `0`.
  - Fixed: `Components.variable_expenses` may now be null, `add_b2b` sets null, and expenses,
    net profit and ROI come out null (GV-018).
- Store-timezone day boundary (Asia/Kolkata and America/New_York):
  `test_book_gaps.py::test_order_near_local_midnight_lands_on_the_store_local_day`.
- Also pinned:
  - `test_daily_pnl_is_limited_to_93_days`: 400, per `.claude/rules/errors.md`;
  - `test_yoy_maps_29_february_to_28_february`.

- Today / Yesterday / MTD / Last month are pinned through the existing `report.today_in` seam
  (monkeypatched in tests):
  - `test_profit_api.py::test_tiles_follow_the_store_local_today` checks the tile windows, that
    they equal custom-period summaries, and that a one-store scope asks for that store's timezone.
  - `test_missing_fx_rate_nulls_tile_changes_end_to_end` checks FX_MISSING tile changes over the
    API.
