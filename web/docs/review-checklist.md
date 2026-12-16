# Web review checklist

Walk this before calling web work done.

| Area | Fails when |
|---|---|
| Layer | a component sits in the wrong layer, or imports a higher layer, a page or a service |
| Pages | a page imports another page folder; a raw `<button>/<input>/<select>/<textarea>/<table>` in a page |
| Boundaries | `fetch` outside `services/http`; `localStorage` outside `services/storage` |
| Folder | no `index.ts`; file prefix does not match the folder; layer barrel not updated |
| Registry | new component without a row in `components.md` |
| Types | props defined inline instead of `X.Types.ts`; any `any` |
| Styling | arbitrary colour; visual utilities in a page or template; a new rule in `design/base.css` that styles a component |
| Money / time | amount not via `<Money>`; client-side money arithmetic; time not via `<When tz>` |
| States | loading, empty, error or filled state missing |
| Accessibility | icon button without `aria-label`; input without label; status by colour only; target < 44 px; axe fails |
| Mobile | layout breaks at 390×844 |
| Guard | `src/test/guards/structure.test.ts` fails, or `ALLOWED` was raised instead of the code fixed |
| Visual quality | a sign from `visual-quality.md` (uppercase tracked labels, weights 700+, off-scale spacing or radius, gradients, glows, looping motion, emoji, copy with `!`); the `visual-slop` guard rule fails |
| Gates | `npm test` and `npm run build` pass; screen checked in the browser in both themes |
