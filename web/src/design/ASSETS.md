# Design assets and licences (WP-02)

No vendor assets. Never add the vendor name, logo, wordmark, icons,
illustrations, screenshots, CSS or copy text; UI labels say "Compat mode".
Allow-list entries for the automated scan live in the table below.

| Asset | Source | Licence | Notes |
| ----- | ------ | ------- | ----- |
| Icons | `lucide-react` npm package | ISC | Only icon source; imported per component |
| UI font (parity + rama fallback) | System stack (Inter, -apple-system, Segoe UI, sans-serif) | System | No font files bundled |
| RAMA brand fonts | `--font-sans: "IBM Plex Sans"`, `--font-mono: "IBM Plex Mono"` | OFL 1.1 (files not bundled yet) | Listed as token names only; add files + download source before use |
| Display font (rama stub) | `--font-display` fallback Fraunces | OFL 1.1 (not bundled) | Stub reference in rama.css comments |
| Brand mark | Original (Layers3 lucide glyph in `Brand`) | ISC (glyph) | Original composition, no vendor marks |
| Profit chart marks (SCR-012) | Original, generated at runtime from API values (`src/pages/profit/Chart/Chart.Layout.tsx`) | Project code | Bars/line only, token colours, no artwork; allow-listed in `tests/ip/no_vendor_assets.test.ts` |
| Trend sparklines (SCR-015) | Original, generated at runtime from API values (`src/pages/profit/Trends/Parts/Sparkline/Sparkline.Component.tsx`) | Project code | One polyline per row in `currentColor`; allow-listed in `tests/ip/no_vendor_assets.test.ts` |
| Region tile cartogram (SCR-014) | Original equal-size tile positions written for this project (`src/utils/geo/geo.ts`) | Project code | No boundary data or map service; buttons styled with tokens (no SVG) |

## Token contrast (WCAG 2.1)

Computed with the WCAG relative-luminance formula; AA thresholds: 4.5:1
body text, 3:1 large text and UI components. Source of values:
`tokens.css` (parity-dark, parity-light) and `themes/rama.css`.

| Pair | Min | parity-dark | parity-light | rama |
| ---- | --- | ----------- | ------------ | ---- |
| Body text on page bg | 4.5:1 | 15.42:1 | 15.15:1 | 15.62:1 |
| Body text on surface | 4.5:1 | 13.69:1 | 16.26:1 | 13.52:1 |
| Muted text on surface | 4.5:1 | 6.69:1 | 6.18:1 | 7.19:1 |
| Button label on button | 4.5:1 | 7.83:1 | 6.66:1 | 7.69:1 |
| Accent/link on page bg | 4.5:1 | 8.45:1 | 6.20:1 | 7.73:1 |
| Warning on warning chip | 4.5:1 | 7.82:1 | 5.80:1 | 8.09:1 |
| Danger on danger chip | 4.5:1 | 9.57:1 | 7.08:1 | 9.00:1 |
| Success on success chip | 4.5:1 | 9.36:1 | 5.94:1 | 8.35:1 |
| Info on info chip | 4.5:1 | 8.48:1 | 5.83:1 | 7.54:1 |
| Control border on surface (UI) | 3.0:1 | 3.97:1 | 3.03:1 | 3.46:1 |
| Tile text on tile Today | 3.0:1 | 5.24:1 | 5.24:1 | 5.72:1 |
| Tile text on tile Yesterday | 3.0:1 | 4.83:1 | 4.83:1 | 4.51:1 |
| Tile text on tile MTD | 3.0:1 | 6.30:1 | 6.30:1 | 6.30:1 |
| Tile text on tile Forecast | 3.0:1 | 5.91:1 | 5.91:1 | 4.54:1 |
| Tile text on tile Last month | 3.0:1 | 6.76:1 | 6.76:1 | 6.76:1 |

