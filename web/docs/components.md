# Component registry

One row per component. Search here before building anything. A new component folder without
a row fails review (see `review-checklist.md`).

Status: `legacy` = in `src/components/ui/` or `src/components/`, not yet moved to its layer ·
`planned` = in the plan, not built · `ready` = in its layer folder, Tailwind, tests, catalogue entry.

## Atoms

| Name | Purpose | Status | Today |
|---|---|---|---|
| Button | one click action; primary / secondary / text / danger; sizes; loading | legacy (unused by pages) | `ui/Button.tsx` |
| IconButton | icon-only action with required `aria-label` | planned | – |
| Input | single-line text, number, date | legacy (unused by pages) | `ui/Input.tsx` |
| Select | one value from a list | legacy (unused by pages) | `ui/Select.tsx` |
| Checkbox | boolean in a form | planned | – |
| Textarea | multi-line text | planned | – |
| Text / Heading | type scale wrappers | planned | – |
| Badge | small status label | planned | – |
| Spinner / Skeleton | loading indicators | planned | – |
| Money | amount from a 4-dp string, HALF_EVEN at render, null → "—" | legacy | `ui/Money.tsx` |
| When | instant rendered in an explicit timezone | legacy | `ui/When.tsx` (+ duplicate re-export `components/When.tsx`) |
| StaleBadge | stale-data marker | legacy | `ui/StaleBadge.tsx` |

## Molecules

| Name | Purpose | Status | Today |
|---|---|---|---|
| Field | label + control + hint + error, wires `aria-describedby` | planned | – |
| StatusBadge | tone + icon + text (never colour alone) | legacy | `ui/StatusBadge.tsx` |
| ChannelChips | channel filter chips | legacy | `ui/ChannelChips.tsx` |
| EntitySwitch | entity / consolidated switch | legacy | `ui/EntitySwitch.tsx` |
| ViewTabs | local view tabs | legacy | `ui/ViewTabs.tsx` |
| ColumnPicker | choose table columns | legacy | `ui/ColumnPicker.tsx` |
| GroupBy | group-by dimension picker | legacy | `ui/GroupBy.tsx` |
| MorePopover | "More" P&L popover on a tile | legacy | `ui/MorePopover.tsx` |
| Pagination | page navigation | planned | – |
| FilePicker | choose a CSV / file | planned | – |
| SearchBox | input with search action | planned | – |

## Organisms

| Name | Purpose | Status | Today |
|---|---|---|---|
| DataTable | table + toolbar, column picker, group-by, export, loading / empty / error | planned | `ui/Table.tsx` (bare) + hand-built tables in pages |
| FilterBar | screen filters row | planned | – |
| PeriodTiles / Tile | period KPI tiles | legacy | `ui/PeriodTiles.tsx`, `ui/Tile.tsx` |
| Heatmap | P&L heatmap | legacy | `ui/Heatmap.tsx` |
| DataQualityBar | freshness and completeness bar | legacy | `components/DataQualityBar.tsx` |
| LineageDrawer | lineage behind every number | legacy | `components/LineageDrawer.tsx` |
| Dialog | modal task | legacy | `ui/Dialog.tsx` |
| CommandPalette | Ctrl-K screen search | legacy | `shell/CommandPalette.tsx` |
| Sidebar | navigation | legacy | `ui/Sidebar.tsx`, `shell/Shell.tsx` |

## Templates

| Name | Purpose | Status | Today |
|---|---|---|---|
| AppShell | sidebar + top bar + quality bar + content | legacy | `shell/Shell.tsx` |
| PageLayout | header (title, module tag, screen contract) + tabs + body | planned | built inline per screen |
| AuthLayout | sign-in shell | planned | `pages/Login.tsx` |
| EmptyState / ErrorState / LoadingState | page-level states | legacy | `ui/EmptyState.tsx`, `ui/ErrorState.tsx` |
| DataQualityBarSlot | placeholder bar in preview | legacy | `ui/DataQualityBarSlot.tsx` |
