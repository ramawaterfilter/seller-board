# Component registry

One row per component. Search here before building anything. A new component folder without
a row fails review (see `review-checklist.md`).

Status: `legacy` = in `src/components/ui/` or `src/components/`, not yet moved to its layer ·
`planned` = in the plan, not built · `ready` = in its layer folder, Tailwind, tests, catalogue entry.

## Atoms

| Name | Purpose | Status | Today |
|---|---|---|---|
| Button | one click action; primary / secondary / ghost / danger; icon; loading; 44 px | ready | `atoms/Button` (legacy `ui/Button.tsx` still used by old screens) |
| IconButton | icon-only action with required label | ready | `atoms/IconButton` |
| Input | text, number, date, file; danger border when invalid | ready | `atoms/Input` (exports `CONTROL`) |
| Select | one value from a list | ready | `atoms/Select` |
| Checkbox | boolean with label; row is the 44 px target | ready | `atoms/Checkbox` |
| Textarea | multi-line text; `mono` for CSV | ready | `atoms/Textarea` |
| Text | the only way screens colour or size text: tone (default, muted, semantic), size, mono, tabular, block | ready | `atoms/Text` |
| Badge | status as icon + text + tone | ready | `atoms/Badge` (replaces `ui/StatusBadge` on migrated screens) |
| Spinner / Skeleton | loading indicators | planned | – |
| Money / MoneyText | amount from a 4-dp string, HALF_EVEN, tabular; null → "—" | ready | `atoms/Money` (`ui/Money.tsx` re-exports) |
| When | instant rendered in an explicit timezone | legacy | `ui/When.tsx` (+ duplicate re-export `components/When.tsx`) |
| StaleBadge | stale-data marker | legacy | `ui/StaleBadge.tsx` |

## Molecules

| Name | Purpose | Status | Today |
|---|---|---|---|
| Field | label + control + hint + error, wires ids and `aria-describedby` | ready | `molecules/Field` |
| StatusBadge | tone + icon + text (never colour alone) | legacy | `ui/StatusBadge.tsx` |
| ChannelChips | channel filter chips | legacy | `ui/ChannelChips.tsx` |
| EntitySwitch | entity / consolidated switch | legacy | `ui/EntitySwitch.tsx` |
| ViewTabs | local view tabs | legacy | `ui/ViewTabs.tsx` |
| ColumnPicker | choose table columns | legacy | `ui/ColumnPicker.tsx` |
| GroupBy | group-by dimension picker | legacy | `ui/GroupBy.tsx` |
| MorePopover | "More" P&L popover on a tile | legacy | `ui/MorePopover.tsx` |
| Panel | titled card section: description, actions, footer, flush body | ready | `molecules/Panel` |
| Notice | inline message, icon + text, alert for danger | ready | `molecules/Notice` |
| StatCard | label + figure + one quiet detail line (no sparklines) | ready | `molecules/StatCard` |
| ConfirmDelete | button that asks before deleting (copied 4× in costs screens) | planned | per-screen copies |
| Pagination | page navigation | planned | – |
| FilePicker | choose a CSV / file | planned | – |
| SearchBox | input with search action | planned | – |

## Organisms

| Name | Purpose | Status | Today |
|---|---|---|---|
| DataTable | columns config, row header, right-aligned tabular numbers, loading and empty rows | ready (no sort / column picker yet) | `organisms/DataTable` |
| FilterBar | screen filters row | planned | – |
| PeriodTiles / Tile | period KPI tiles | legacy | `ui/PeriodTiles.tsx`, `ui/Tile.tsx` |
| Heatmap | P&L heatmap | legacy | `ui/Heatmap.tsx` |
| DataQualityBar | freshness and completeness bar | legacy | `components/DataQualityBar.tsx` |
| LineageDrawer | lineage behind every number | legacy | `components/LineageDrawer.tsx` |
| Dialog | modal task | legacy | `ui/Dialog.tsx` |
| CommandPalette | Ctrl-K screen search | legacy | `shell/CommandPalette.tsx` |
| Sidebar | navigation | legacy | `ui/Sidebar.tsx`, `shell/Shell.tsx` |

## Screens migrated (pages/<group>/X/X.Layout.tsx)

Costs group (2026-12-16): Products, CogsBatches, LandedCost, CostImport (+ recurring feeds), Bundles,
Expenses (indirect + variable), FeeMapping, ShippingProfiles (+ Parts/ReturnProfiles), PaymentFees,
OrderRules, RefundsReport, Courier. All other screens are still legacy.

## Templates

| Name | Purpose | Status | Today |
|---|---|---|---|
| AppShell | sidebar + top bar + quality bar + content | legacy | `shell/Shell.tsx` |
| PageLayout | header (title, module tag, screen contract) + tabs + body | planned | built inline per screen |
| AuthLayout | sign-in shell | planned | `pages/Login.tsx` |
| EmptyState / ErrorState | page-level states with next action / retry | ready | `templates/EmptyState`, `templates/ErrorState` (legacy `ui/*` still used by old screens) |
| DataQualityBarSlot | placeholder bar in preview | legacy | `ui/DataQualityBarSlot.tsx` |
