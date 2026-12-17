# Component registry

One row per component. Search here before building anything. A new component folder without
a row fails review (see `review-checklist.md`).

Status: `legacy` = old location, not yet moved (none left after phase 6) ·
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
| Eyebrow | small capitals label over an auth heading (accent) or a sidebar group (muted); capitals from the text, no tracking (owner decision 2026-12-17) | ready | `atoms/Eyebrow` |
| Badge | status as icon + text + tone | ready | `atoms/Badge` (replaces `ui/StatusBadge` on migrated screens) |
| Spinner / Skeleton | loading indicators | planned | – |
| Money / MoneyText | amount from a 4-dp string, HALF_EVEN, tabular; null → "—" | ready | `atoms/Money` (`ui/Money.tsx` re-exports) |
| When | instant rendered in an explicit timezone | ready | `atoms/When` |
| Brand | wordmark + mark, muted lower-case sub-label | ready | `atoms/Brand` |

## Molecules

| Name | Purpose | Status | Today |
|---|---|---|---|
| Field | label + control + hint + error, wires ids and `aria-describedby` | ready | `molecules/Field` |
| ThemeToggle | dark / light switch (IconButton) | ready | `molecules/ThemeToggle` |
| ChoiceCard | large selectable card (workspace picker) | ready | `molecules/ChoiceCard` |
| PasswordInput | password field with show / hide | ready | `molecules/PasswordInput` |
| Tabs | accessible tab list (roles, aria-controls / ids, keyboard) | ready | `molecules/Tabs` (legacy `ui/ViewTabs.tsx` still on profit tabs) |
| MorePopover | "More" P&L popover on a tile | ready | `molecules/MorePopover` |
| Panel | titled card section: description, actions, footer, flush body; `onSubmit` renders a form | ready | `molecules/Panel` |
| Notice | inline message, icon + text, alert for danger | ready | `molecules/Notice` |
| StatCard | label + figure + one quiet detail line (no sparklines) | ready | `molecules/StatCard` |
| MetricTile / MetricLine | period tile with figure lines (Overview, Summary) | ready | `molecules/MetricTile` |
| TargetRule / TargetStatus | target vs actual rule and status | ready | `molecules/TargetRule` |
| ToggleGroup | pressed-button group for a view switch (aria-pressed) | ready | `molecules/ToggleGroup` |
| ShareBar | one stacked bar of shares, chart tokens | ready | `molecules/ShareBar` |
| ConfirmDelete | delete only after a second click, with cancel; names "Delete <name>" / "Confirm delete" | ready | `molecules/ConfirmDelete` |
| Flags | data-quality flags on a figure as quiet badges | ready | `molecules/Flags` |
| Pagination | page navigation | planned | – |
| FilePicker | choose a CSV / file | planned | – |
| SearchBox | input with search action | planned | – |

## Organisms

| Name | Purpose | Status | Today |
|---|---|---|---|
| DataTable | columns config, row header, right-aligned tabular numbers, loading and empty rows | ready (no sort / column picker yet) | `organisms/DataTable` |
| ReportTable | DataTable plus total / muted rows, heat tints and a detail row (P&L, trends, mix) | ready | `organisms/ReportTable` |
| RegionTileMap | equal-tile region cartogram with heat tints, unknown outlined | ready | `organisms/RegionTileMap` |
| FilterBar | screen filters row | planned | – |
| DataQualityBar | freshness and completeness bar (preference via `hooks/usePreference`) | ready | `organisms/DataQualityBar` |
| LineageDrawer | lineage behind every number; `LineageButton` | ready | `organisms/LineageDrawer` |
| Dialog | modal task: focus trap, Esc, labelled title | ready | `organisms/Dialog` |
| CommandPalette | Ctrl-K screen search over config/nav | ready | `organisms/CommandPalette` |
| Sidebar | navigation groups with module tags; horizontal on phones, rail at 640, full at 1024 | ready | `organisms/Sidebar` |
| TopBar | entity / reporting-data filters, search, workspace, theme, account | ready | `organisms/TopBar` |
| ReportFilters | store / period / currency row on reporting screens | ready | `organisms/ReportFilters` |
| ScreenContractDrawer | F / REQ / CALC ids of the screen | ready | `organisms/ScreenContractDrawer` |

## Screens migrated (pages/<group>/X/X.Layout.tsx)

All groups migrated 2026-12-16; auth (Login, WorkspacePicker) is in `pages/auth/` and its copy was
decided 2026-12-17 (eyebrows kept as the Eyebrow atom, headline "Sign in"):
costs (13 screens), profit (Overview, PnL, Chart, OrderItems, Regions, Trends, Mix, Summary, Targets),
b2b (B2BCustomers, InvoiceEntry, Invoices, B2BImport, TaxMasters, CollectionsList, Performance),
settings (AccountSettings, Users, MyAccess, Help, Diagnostics), channels (Channels), reports
(ReportsCatalogue, Schedules, Cashflow, AccountingExport), inventory (6), customers (4), exceptions (4).

## Templates

| Name | Purpose | Status | Today |
|---|---|---|---|
| AppShell | sidebar + top bar + heading + tabs + filters + quality bar + content slots | ready | `templates/AppShell` |
| PageLayout | header (title, module tag, screen contract) + tabs + body | planned | built inline per screen |
| AuthLayout | sign-in / loading / workspace-picker frame | ready | `templates/AuthLayout` |
| EmptyState / ErrorState | page-level states with next action / retry | ready | `templates/EmptyState`, `templates/ErrorState` (legacy `ui/*` still used by old screens) |
