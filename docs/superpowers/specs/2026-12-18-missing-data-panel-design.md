# Missing data panel (SCR-130 extension) — short design

Approved by the owner 2026-12-18 ("Yes, build it").

## Intent
One place to see every data gap behind the flags on the profit screens (COGS missing, orders
without courier charges, payment fee estimates, …) and fix the uploadable ones in place, instead
of hunting across five screens.

## Goals / non-goals
- Goals: list the affected products / orders for the selected filters and period; upload product
  costs and courier invoices from the panel; counts and flags refresh after an upload.
- Non-goals: no new storage, no new import format, no new screen or menu entry (the register is
  locked; a new SCR needs change control), no payment-fee upload (actual fees come from the
  payout sync).
- Anti-goals: an upload path that skips the existing validate -> commit checks, permissions or
  audit; lists that disagree with the flags on screen.

## Approaches
1. **Panel opened from the data-quality bar (chosen).** SCR-130 is global, so no route or register
   change; same filters and the same profit book as the flags.
2. New page under its own route: needs a register entry and change control (WP-30). Rejected.
3. Tabs on the Product import screen (SCR-023): wrong home for courier / fees. Rejected.

## Design
- API `GET /api/v1/data-quality/items?check=COGS_MISSING|COURIER_PARTIAL|PAYMENT_FEE_ESTIMATED`
  plus the usual report filters. Builds one profit book at order grain (same scope and period
  as `/data-quality`) and returns `{check, total, items[<=500], stores, from, to}`.
  - COGS_MISSING: one row per variant sold without COGS: sku, title, store, currency, units,
    first/last sale day. Hidden and merged variants excluded (same rule as the bar).
  - COURIER_PARTIAL: orders with no shipping or return cost because no courier charge matched
    and no profile exists: order ref, store, day, which part is missing.
  - PAYMENT_FEE_ESTIMATED: orders whose payment fee is a rule estimate: order ref, store, day, fee.
- The bar gains a `COURIER_PARTIAL` check ("Orders without courier charges", warning, SCR-033).
- Web: the bar's issue pill area gets a "Missing data" button opening a wide `Dialog` with `Tabs`:
  COGS · Courier · Payment fees · Other. COGS tab: table, "Download as cost CSV" (sku,
  receipt_date = first sale day, unit_cost blank, currency, comment) and the existing
  `CostImport` in compact mode (import panel only). Courier tab: order table and the existing
  `CourierActuals`. Payment fees tab: table plus a note. Other tab: the remaining checks with
  their Fix links. Upload controls only when the user may write costs; uploads refresh the
  lists and the bar.

## Left to the builder
Row cap (500, with total shown), exact column set, empty states.
