import type { ReactNode } from 'react';

/** Period colour of the tile heading (parity profile, DECISIONS 2026-12-14); `neutral` for accounts. */
export type MetricTileTone = 'today' | 'yesterday' | 'mtd' | 'forecast' | 'lastmonth' | 'neutral';

export interface MetricTileProps {
  title: string;
  /** Quiet line under the title (date range, channel · market · currency). */
  meta?: ReactNode;
  tone?: MetricTileTone;
  /** Region name; defaults to the visible title. */
  label?: string;
  /** Heading as <summary> of an open <details>, so the figures can be folded away. */
  collapsible?: boolean;
  /** Buttons under the figures. */
  actions?: ReactNode;
  children: ReactNode;
}

export interface MetricLineProps {
  label: ReactNode;
  value: ReactNode;
  /** One quiet line under a lead figure (change vs prior, run-rate note). */
  detail?: ReactNode;
  /** Anything else under the figure: a target rule, the source-currency amount. */
  extra?: ReactNode;
  /** `lead` stacks label over a large figure; `row` puts label and figure on one line. */
  variant?: 'lead' | 'row';
  /** Net profit: the figure that matters, in the accent. */
  emphasis?: boolean;
  /** Id of the element describing the figure (e.g. its source-currency amount). */
  describedBy?: string;
}
