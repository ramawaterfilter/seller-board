import type { ReactNode } from 'react';

export interface AppShellHeading {
  /** Module tag shown in the breadcrumb and as a badge (e.g. M13); omitted in production builds. */
  module?: string;
  title: string;
  /** Register name of the screen. */
  description: string;
  /** Release chip (e.g. R1); omitted when empty. */
  release?: string;
}

export interface AppShellProps {
  sidebar: ReactNode;
  topBar: ReactNode;
  /** One quiet line above the page (e.g. the interface-preview note). */
  banner?: string;
  /** Breadcrumb + title block; omitted on pages that are not register screens. */
  heading?: AppShellHeading;
  /** Actions next to the title (e.g. the screen-contract button). */
  actions?: ReactNode;
  /** Related-screen tabs. */
  tabs?: ReactNode;
  /** Report filter row. */
  filters?: ReactNode;
  /** Data-quality bar. */
  quality?: ReactNode;
  /** Quiet footer line on the right. */
  footnote: string;
  /** Dialogs and palettes rendered outside the layout. */
  overlays?: ReactNode;
  children: ReactNode;
}
