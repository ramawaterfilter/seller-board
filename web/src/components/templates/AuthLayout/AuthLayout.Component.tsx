/* Layer: templates > AuthLayout. Purpose: the frame of the pages before a workspace is open
   (session loading, sign in, workspace choice): brand header with actions, optional brand column,
   content (in a card beside the brand column), footer. Eyebrows keep the mockup's capitals as
   literal text (owner decision pending); no tracking, weight 500. No data. */
import { ShieldCheck } from 'lucide-react';
import { Brand } from '../../atoms/Brand';
import type { AuthHeading, AuthLayoutProps } from './AuthLayout.Types';

function Heading({ heading, level, id }: { heading: AuthHeading; level: 'h1' | 'h2'; id: string }) {
  const H = level;
  return <div className="flex flex-col gap-2">
    {heading.icon && <span aria-hidden="true" className="mb-3 inline-flex size-12 items-center justify-center rounded-lg
      bg-accent-soft text-accent">{heading.icon}</span>}
    <span className="text-xs font-medium text-accent">{heading.eyebrow}</span>
    <H id={id} className="m-0 text-xl font-medium tracking-normal text-text">{heading.title}</H>
    <div className="text-sm text-muted">{heading.lead}</div>
  </div>;
}

export function AuthLayout({ actions, banner, intro, heading, busy, children, secondary, footer }: AuthLayoutProps) {
  const body = <>
    {heading && <Heading heading={heading} level={intro ? 'h2' : 'h1'} id="auth-title" />}
    {children}
    {secondary && <div className="flex flex-col gap-2 border-t border-line pt-5">{secondary}</div>}
  </>;
  return <div className="flex min-h-screen flex-col bg-bg font-ui text-md text-text">
    <header className="flex items-center justify-between gap-4 px-5 py-5 lg:px-[5%]">{/* 5% gutter as the mockup */}
      <Brand /><div className="flex items-center gap-2">{actions}</div></header>
    {banner && <div className="px-5 lg:px-[5%]">{banner}</div>}
    <main id="main" aria-busy={busy || undefined} className={intro
      ? 'mx-auto grid w-full max-w-5xl flex-1 items-center gap-8 px-4 py-6 lg:grid-cols-[1fr_26rem] lg:gap-20 lg:py-12'
      : 'mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-4 py-8 lg:py-16'}>{/* 26rem card column (420 px) */}
      {intro && <div className="flex flex-col items-center gap-5 text-center lg:items-start lg:text-left">
        <span className="text-xs font-medium text-accent">{intro.eyebrow}</span>
        <h1 className="m-0 text-[1.75rem] leading-tight font-medium tracking-normal text-text lg:text-[2.5rem]">
          {/* display size: no token above xl (22 px) */}
          {intro.title}<br /><span className="text-accent">{intro.accent}</span></h1>
        <p className="m-0 hidden max-w-md text-lg text-muted lg:block">{intro.lead}</p>
        <ul aria-label="Channels" className="m-0 hidden list-none flex-wrap gap-3 p-0 lg:flex">
          {intro.tags.map(t => <li key={t} className="rounded-md border border-line px-4 py-2 text-sm font-medium">{t}</li>)}</ul>
        <p className="m-0 mt-6 hidden items-center gap-2 text-xs text-muted lg:flex">
          <ShieldCheck size={16} aria-hidden="true" />{intro.footnote}</p>
      </div>}
      {intro ? <section aria-labelledby={heading ? 'auth-title' : undefined}
        className="flex flex-col gap-5 rounded-xl border border-line bg-surface p-6 shadow-high sm:p-8">{body}</section> : body}
    </main>
    {footer && <footer className="flex flex-col justify-between gap-2 border-t border-line px-5 py-5 text-xs text-muted sm:flex-row lg:px-[5%]">
      <span>{footer.title}</span><span>{footer.detail}</span></footer>}
  </div>;
}
