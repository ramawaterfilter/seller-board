# File templates

Copy the block for your layer, then rename `X`. Rules: `conventions.md`.

## Atom or molecule: `src/components/<layer>/X/`

`X.Types.ts`
```ts
import type { ReactNode } from 'react';

export type XVariant = 'primary' | 'secondary';

export interface XProps {
  children?: ReactNode;
  variant?: XVariant;
  className?: string;
}
```

`X.Component.tsx`
```tsx
/* Layer: <atoms|molecules> > X. Purpose: <one line>. */
import { cx } from '../../../utils/cx';
import type { XProps, XVariant } from './X.Types';

const VARIANT: Record<XVariant, string> = {
  primary: 'bg-accent text-on-accent',
  secondary: 'border border-line bg-surface text-text',
};

export function X({ children, variant = 'primary', className }: XProps) {
  return <span className={cx('inline-flex items-center gap-2', VARIANT[variant], className)}>{children}</span>;
}
```

`X.Tests.tsx`: renders, each variant (Vitest picks up `*.Tests.ts(x)`), one accessibility attribute, and disabled/error states
where they exist.

`index.ts`
```ts
export { X } from './X.Component';
export type { XProps } from './X.Types';
```

Then add `export * from './X';` to `src/components/<layer>/index.ts`, a row to `components.md`
and a section in `src/dev/Catalogue.tsx` showing every state.

## Organism: `src/components/organisms/X/`

Same files as an atom. Data comes in through props or a hook from `src/hooks`, never from
`services/` directly. Test the loading, empty, error and filled states.

## Template: `src/components/templates/X/`

Same files. Props are slots (`header`, `tabs`, `children`). No data fetching. Test that each
slot renders in place.

## Screen: `src/pages/<group>/X/`

```
X/
├── X.Layout.tsx      composes a template + organisms; owns screen state
├── X.Services.ts     the calls this screen makes, via src/services/<context>
├── X.Types.ts
├── X.Tests.tsx       loading, empty, error, filled; the main interaction
├── Parts/            pieces only this screen uses (same five-file pattern)
└── index.ts          export { X } from './X.Layout';
```

`X.Layout.tsx` uses layout utilities only. Every control comes from a component layer.
A part that gains a second user moves up to `organisms/` in the same change.

## Service: `src/services/<context>/`

```
<context>.types.ts     wire types (money as 4-dp strings + currency)
<context>.service.ts   functions calling services/http; no React
index.ts
```
