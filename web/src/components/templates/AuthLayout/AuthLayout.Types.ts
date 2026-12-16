import type { ReactNode } from 'react';

/** Brand column of the sign-in page. */
export interface AuthIntro {
  eyebrow: string;
  /** Headline; `accent` continues it on a second line in the accent colour. */
  title: string;
  accent: string;
  lead: string;
  tags: string[];
  footnote: string;
}

export interface AuthHeading {
  icon?: ReactNode;
  eyebrow: string;
  title: string;
  lead: ReactNode;
}

export interface AuthLayoutProps {
  /** Top-right controls (theme, sign out). */
  actions?: ReactNode;
  /** Message above the page, e.g. a connection error with retry. */
  banner?: ReactNode;
  /** Sign-in brand column; with it the content sits in a card beside it and the heading is h2. */
  intro?: AuthIntro;
  heading?: AuthHeading;
  /** Marks the main region busy (session loading). */
  busy?: boolean;
  children?: ReactNode;
  /** Secondary content under a hairline (help text, preview entry). */
  secondary?: ReactNode;
  footer?: { title: string; detail: string };
}
