/* Layer: molecules > ChoiceCard. Purpose: one large choice in a list (e.g. a workspace): icon,
   title, quiet detail, arrow. The whole card is the button; hairline border turns accent on hover. */
import { ArrowRight } from 'lucide-react';
import type { ChoiceCardProps } from './ChoiceCard.Types';

export function ChoiceCard({ icon, title, detail, onClick }: ChoiceCardProps) {
  return <button type="button" onClick={onClick}
    className="flex w-full cursor-pointer items-center gap-4 rounded-lg border border-line bg-surface p-5 text-left
      text-text transition-colors duration-150 ease-standard hover:border-accent focus-visible:outline-2
      focus-visible:outline-offset-2 focus-visible:outline-accent">
    <span aria-hidden="true" className="text-accent">{icon}</span>
    <span className="flex min-w-0 flex-1 flex-col gap-1">
      <span className="text-md font-medium">{title}</span>
      {detail && <span className="text-xs wrap-anywhere text-muted">{detail}</span>}</span>
    <ArrowRight size={18} aria-hidden="true" />
  </button>;
}
