# Visual quality (craft rules for RCI)

Adapted for RCI from **unslop** by Damir Sokolovsky ([@heydamir](https://x.com/heydamir)),
<https://github.com/heydamir/unslop>, licensed CC BY 4.0. Keep this credit in copies and
adaptations. Upstream: `skills/unslop/SKILL.md`, `references/signs.md`, `references/tokens.md`.

RCI is a finance dashboard people read for hours. The chrome stays quiet. The richness goes into
the one or two things each screen exists to show: the P&L heatmap, a trend chart, the period
tiles. Every size, colour and word is deliberate. Mechanical signs are enforced by the
`visual-slop` rule in `src/test/guards/structure.test.ts` (TSX only, zero allowed).

## Mode for this app: polish, not redesign

unslop's audit rates our UI **light slop**: no emoji, glows, gradients or looping motion, and
Lucide icons only. Its rule for light slop is polish mode: keep the palette, type, layout and
information architecture, and fix only the signs found. RCI also replicates the owner's mockup,
so these rules never move a section, rename a screen or change the IA. They decide how each new
atom, molecule and migrated screen is drawn.

## Direction (unslop's five lines, for RCI)

- **Product.** Profit, costs and cash for one business across Amazon, Shopify and B2B, per entity and consolidated.
- **Character.** Exact, calm, accountable.
- **World.** A finance desk at month end: ledgers, reconciliations, numbers that must tie out.
- **Moments.** The P&L heatmap and the main trend chart. Colour carries meaning there; nowhere else.
- **Signature.** Lineage: every number opens where it came from (SCR-129). The quiet
  "number → source" affordance is the detail only this product has.

## Passes (apply in this order to any new or migrated screen)

1. **Spacing.** 4 px grid only (Tailwind `n × 4 px`; no `-[13px]` arbitrary values). Equal things
   get equal sizes. Gaps inside a group are smaller than gaps between groups. Rows: 32 compact,
   36 default, 44 touch (our 44 px target rule). Nav rows 32–36 with 2–4 between.
2. **Colour.** Neutral surfaces from the token ramp. One accent, used for the primary action, the
   selection and the one figure that matters. Semantic colours (success, warning, danger) only
   carry meaning, and always with an icon or text (our colour-blind rule). No hue gradients,
   gradient text, glows or coloured shadows. Hairline borders. On dark, depth comes from surface
   steps, not shadows.
3. **Icons.** Lucide only, one size (16 or 18), stroke 1.5, coloured by its text role. Same icon box
   width in every row. No emoji anywhere.
4. **Copy.** Titles name the context (screen or period), not a greeting. No exclamation marks; no
   trailing periods on labels or buttons. A change says what it compares to (`+12% vs last month`).
   No hype words. Short labels (`Search`). Never invent data. Use plausible synthetic data in demos.
5. **Type.** Interface weights 400 and 500, 600 at most for rare emphasis; never 700+. Hierarchy from
   size and colour. Sentence case: no uppercase tracked labels (exception: the `Eyebrow` atom, owner decision 2026-12-17). No negative tracking under 16 px.
   All figures `tabular-nums` in one format (`<Money>` already formats; keep it one format per table).
   No italic for emphasis.
6. **Layout.** App proportions: sidebar 240–280, content fluid to about 1440–1600, page padding 24–32.
   One main chart at least two thirds wide; the block next to it is a list or table, not a second
   chart. Stat cards in a row share one height.
7. **Details.** Radius by size with nested math (inner = outer − padding, at least 4): controls 8,
   cards 12, panels 16, tags 4. Not everything is a pill. Counts and meta are quiet text. Shortcuts
   are keycaps. Charts: muted grid, one accent per chart, neutral steps for the rest, chart type by
   data. Stat cards are label + figure + change, with no sparkline decoration. Visible focus ring.
8. **Visuals.** A dashboard needs no hero art. The product's own data is the visual.
9. **Motion.** One curve `cubic-bezier(0.22, 1, 0.36, 1)`. 120–180 ms for hover and press, 160–220 for
   menus. Animate colour, opacity and transform only. No pulse, ping, bounce, `transition-all` or
   hover scaling. Respect reduced motion.

## Audit of today's UI (2026-12-16)

Signs found in the legacy stylesheet and screens before the migration. Status after phase 6
(2026-12-16, legacy stylesheet deleted): weights 650–750, negative tracking, off-scale radii and
the gradient are gone (components use weights 400–600, radius 4/8/12/16). Owner decisions
2026-12-17: the uppercase eyebrows are kept (one `Eyebrow` atom, no tracking), the sign-in headline is
"Sign in", the five period-tile colours are kept.

| Sign | Where | Fix at migration |
|---|---|---|
| Uppercase tracked labels (letter-spacing 1.4–1.6 px, one at 9 px) | sidebar group labels, login eyebrows ("ONE CLEAR VIEW OF YOUR BUSINESS", "YOUR WORKSPACE AWAITS"), `dq-caption` | **decided 2026-12-17: kept** as capitals, normal tracking, 12 px, one `atoms/Eyebrow` (sidebar, sign-in, workspace picker); `dq-caption` was never capitals and stays "Data quality" |
| Heavy weights 650–750 (5 rules) | headings, tile figures | 500, with 600 max |
| Negative tracking (−0.4 to −1.9 px) | headings incl. small text | 0 under 16 px; −0.02 em only on large display text |
| Off-scale radii 6 / 7 px (20 rules) | buttons, chips, inputs | radius scale 4 / 8 / 12 / 16 with nested math |
| Greeting headline "Welcome back" | `pages/auth/Login` | **decided 2026-12-17: "Sign in"** (product name stays in the lead under it) |
| Colour-coded period tiles (5 hues) | `molecules/MetricTile` (period tones) | **decided 2026-12-17: kept** (parity profile); colour-blind safe because each tile is named by its period text and forecast is also dashed |
| One gradient | `app.css` | remove |

Not found: emoji, glows, coloured shadows, looping animation, `transition-all`, hover scaling,
mixed icon sets.

## Checklist (add to every UI review, with `review-checklist.md`)

- [ ] 4 px grid; equal things equal; groups read as groups
- [ ] Neutral chrome, one accent, semantic colour with icon or text
- [ ] Lucide 16/18 px, one stroke, aligned icon column, no emoji
- [ ] Copy: context titles, no `!`, no trailing periods on labels, changes with a reference
- [ ] Weights 400/500 (600 rare), sentence case, tabular figures in one format
- [ ] Radius scale with nested math; quiet counts; one accent per chart
- [ ] One easing curve; no looping or layout-property animation
- [ ] Template check: swap the product name for another and the screen should no longer fit

To run a full interactive unslop audit on a screen, the skill can be installed as a Claude Code
plugin: `claude plugin install unslop --marketplace heydamir/unslop` (credit as above). The rules
in this file are the RCI decisions and take precedence over the skill's defaults (for example our
mockup-parity IA and the Lucide-only icon set).
