# Web conventions (source of truth for humans and agents)

Read before adding or moving any web code. The plan and its reasons are in
`docs/knowledge-bank/WEB_ARCHITECTURE_PLAN.md` (decision 2026-12-16). The guard
`src/test/guards/structure.test.ts` enforces the rules marked **[guard]**.

## Layers (Atomic Design)

```
styles/tokens → atoms → molecules → organisms → templates → pages
                                       ↑                     ↑
                             hooks, utils, config      services (via X.Services.ts)
```

| I am adding | Layer | Folder |
|---|---|---|
| one visual unit (Button, Input, Money, Badge) | atom | `src/components/atoms/X/` |
| two or three atoms working together (Field, SearchBox, ChannelChips) | molecule | `src/components/molecules/X/` |
| a screen section, may read data through a hook (DataTable, FilterBar, LineageDrawer) | organism | `src/components/organisms/X/` |
| a layout with slots, no data (AppShell, PageLayout, EmptyState) | template | `src/components/templates/X/` |
| a screen with a URL | page | `src/pages/<group>/X/` |
| a call to the API | service | `src/services/<context>/` |
| reusable stateful logic | hook | `src/hooks/useX/` |
| a pure function | util | `src/utils/<name>/` |

Import rules:

| Layer | May import | Must not import |
|---|---|---|
| atoms | styles, utils, types | other component layers, services, pages **[guard]** |
| molecules | atoms, UI hooks | organisms, templates, pages, services **[guard]** |
| organisms | atoms, molecules, organisms, hooks | templates, pages, services **[guard]** (data comes through hooks) |
| templates | any component layer | pages, services **[guard]** |
| pages | everything below, own `Parts/`, own `X.Services.ts` | another page folder **[guard]** |
| services | utils, config, types | components, pages, hooks |

If two pages need the same block, it becomes an organism. If two pages need the same logic,
it becomes a hook or util. Never import across page folders.

## Boundaries

- `fetch` only in `src/services/http/` **[guard]**. It owns the `/api/v1` prefix, CSRF header,
  workspace header, the error envelope and 401 handling.
- `localStorage` / `sessionStorage` only in `src/services/storage/` **[guard]**. Never store
  PII, tokens or money responses (P0 rule in `web/AGENTS.md`).
- Pages use components, never raw `<button>`, `<input>`, `<select>`, `<textarea>` or `<table>`
  **[guard]**. If a component is missing, add it to the right layer first.

## Where shared code lives (after phase 4)

| Need | Import from |
|---|---|
| fetch, `ApiError`, writes with CSRF (`send`), file downloads | `services/http` |
| auth wire types (`Identity`, `Grant`, `Challenge`) | `services/auth` |
| profit wire types (`MoneyValue`, `Flag`, …), `profitPath` | `services/profit` |
| costs wire types, `AMOUNT_PATTERN`, `PNL_LINE_LABELS` | `services/costs` |
| preferences (theme, panel state) | `services/storage` |
| GET with abort / 401 handling | `hooks/useApiGet` |
| writes with busy / error / 409 reload | `hooks/useRunner` |
| report filter context | `hooks/useReportFilter`; pure filter parsing in `utils/reportFilter` |
| stores / reporting currency; a money form's default currency (store, else reporting; never a fixed INR) | `hooks/useWorkspaceDirectory` (`DirectoryContext`, `useFormCurrency`) |
| navigation, screen titles, route matching | `config/nav` |
| ratios, P&L labels, regions, CSV / XLSX | `utils/format`, `utils/pnl`, `utils/geo`, `utils/xlsx` |

Components may `import type` wire types from services; value imports from services stay in screens,
hooks and services **[guard]**.

## Files and naming

| Kind | Pattern | Example |
|---|---|---|
| Component | `X/X.Component.tsx` | `atoms/Button/Button.Component.tsx` |
| Props and local types | `X/X.Types.ts` | `Button.Types.ts` |
| Test | `X/X.Tests.tsx` | `Button.Tests.tsx` |
| Barrel | `X/index.ts`, plus a line in the layer barrel | `export * from './Button'` |
| Screen | `pages/<group>/X/X.Layout.tsx` | `pages/costs/CostImport/CostImport.Layout.tsx` |
| Screen data calls | `X.Services.ts` (wraps `services/<context>`) | `CostImport.Services.ts` |
| One-screen pieces | `pages/<group>/X/Parts/` | `Parts/ImportResult/` |
| Service | lowercase, dotted | `services/costs/costs.service.ts` |
| Hook | `hooks/useX/useX.ts` | `hooks/useApiGet/useApiGet.ts` |
| Util | `utils/x/x.ts` + `x.Tests.ts` | `utils/cx/cx.ts` |

Folders: layer and group folders lowercase (`atoms`, `costs`); component and screen folders
PascalCase. Every component or screen folder has `index.ts` and the matching
`X.Component.tsx` / `X.Layout.tsx` **[guard]**.

## Styling (Tailwind v4)

- Tokens stay the only raw values (`src/design/tokens.css`, themes in `src/design/themes/`).
  `src/design/tailwind.css` maps them with `@theme inline`. Utility names: colours `bg|text|border-{bg, surface,
  surface-alt, sidebar, text, muted, line, line-strong, accent, accent-soft, on-accent, button, success|warning|danger|info
  (+ -soft), chart-1..5, tile-*, on-tile, nav-active, on-nav-active, table-head, overlay}`; type `text-xs..xl`;
  font `font-ui|font-code`; radius `rounded-md|rounded-pill`; shadow `shadow-low|shadow-high`; spacing = n × 4 px.
  Preview every token and component in all themes at `/dev/components` (dev server only). The default palette is reset, so only RCI colours exist.
- No arbitrary colours: `bg-[#…]`, `text-[rgb(…)]` **[guard]**. Arbitrary sizes need a
  comment saying why.
- Visual classes (colour, border, radius, shadow, type) live in atoms and molecules. Pages and
  templates use layout utilities only **[guard: visual-class-in-page]**; text colour and size in a
  screen go through the `Text` atom (`flex`, `grid`, `gap-*`, `col-span-*`, `w-*`,
  `max-w-*`, `p-*`, `m-*`, responsive prefixes).
- Variants are a typed `Record<Variant, string>` in the component, joined with `utils/cx`.
- There is no global stylesheet besides `src/design/base.css` (element defaults on top of
  Preflight). Never add classes there; style inside components.

## Visual quality

How things should look (spacing, colour, type, radius, copy, motion) is in `visual-quality.md`,
adapted from unslop (CC BY 4.0). Its mechanical signs are the guard's `visual-slop` rule **[guard]**.

## Non-negotiables (unchanged, from `web/AGENTS.md`)

Money only through `<Money>` from 4-dp strings, no client-side money arithmetic. Times only
through `<When value tz>`. Lucide icons only. No vendor name. 44 px touch targets, WCAG 2.1 AA in
both themes, axe on every route. A status is never shown by colour alone.

## The guard's allow-list

`ALLOWED` in `src/test/guards/structure.test.ts` lists today's violations with a count per
file. When you remove violations, lower the count, or delete the entry at 0. The test fails
until you do, so the list only shrinks. Never raise a count or add an entry. Fix the code.
