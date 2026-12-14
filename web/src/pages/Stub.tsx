import { Construction } from 'lucide-react';
import { EmptyState } from '../components/ui';

/* WP-02 route stub: screens that are registered but whose data wiring lands in
   a later work package render this explicit unavailable state - never mock
   data. The route table in src/routes.ts is the source of truth for paths. */
export function Stub({ screenId, name }: { screenId: string; name: string }) {
  return <>
    <div className="page-heading"><div>
      <span className="eyebrow">{screenId}</span><h1>{name}</h1></div>
      <Construction size={20} aria-hidden="true" /></div>
    <EmptyState title="Arrives in a later work package"
      detail="The screen exists in the register; its data and calculations are not implemented yet." />
  </>;
}
