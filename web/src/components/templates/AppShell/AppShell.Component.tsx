/* Layer: templates > AppShell. Purpose: the workbench frame. Slots: sidebar, top bar, page heading
   (breadcrumb, title, release chip, actions), related-screen tabs, report filters, data-quality bar,
   content, footer. Mobile: sidebar stacks on top; sm and up: sidebar beside the body. No data. */
import { ChevronRight, ShieldCheck } from 'lucide-react';
import type { AppShellProps } from './AppShell.Types';

export function AppShell({ sidebar, topBar, banner, heading, actions, tabs, filters, quality, footnote, overlays,
  children }: AppShellProps) {
  return <>
    <div className="flex min-h-screen flex-col bg-bg font-ui text-md text-text sm:flex-row">
      <a href="#main" className="fixed -top-24 left-3 z-10 rounded-md bg-surface p-3 text-text focus:top-3">Skip to content</a>
      {sidebar}
      <div className="min-w-0 flex-1">
        {topBar}
        {/* content capped at 1600 px (visual-quality.md §6) */}
        <main id="main" className="mx-auto flex w-full max-w-[100rem] flex-col gap-4 px-4 py-5 lg:px-7">
          {banner && <p className="m-0 flex items-start gap-2 text-xs text-muted">
            <ShieldCheck size={16} aria-hidden="true" /><span>{banner}</span></p>}
          {heading && <div className="flex flex-col gap-2">
            <nav aria-label="Breadcrumb" className="hidden items-center gap-2 text-xs text-muted sm:flex">
              <span>Workspace</span><ChevronRight size={12} aria-hidden="true" />
              {heading.module && <><span>{heading.module}</span><ChevronRight size={12} aria-hidden="true" /></>}
              <span aria-current="page" className="text-text">{heading.title}</span>
              {heading.release && <span className="rounded-sm bg-surface-alt px-2 text-xs text-muted">{heading.release}</span>}
            </nav>
            <div className="flex flex-wrap items-start justify-between gap-4">
              {/* flex-1 + basis: the description wraps beside the actions instead of pushing them to a line of their own */}
              <div className="flex min-w-0 flex-1 basis-72 flex-col gap-1">
                <h1 className="m-0 text-xl font-medium tracking-normal text-text">{heading.title}</h1>
                <p className="m-0 max-w-3xl text-md text-muted">{heading.description}</p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {heading.module && <span className="hidden rounded-sm border border-line px-2 py-1 text-xs text-muted sm:inline">
                  {heading.module}</span>}
                {actions}
              </div>
            </div>
          </div>}
          {tabs}
          {filters}
          {quality}
          {children}
          <footer className="mt-6 flex flex-col justify-between gap-2 border-t border-line pt-4 text-xs text-muted sm:flex-row">
            <span>Rama Commerce Intelligence</span><span>{footnote}</span></footer>
        </main>
      </div>
    </div>
    {overlays}
  </>;
}
