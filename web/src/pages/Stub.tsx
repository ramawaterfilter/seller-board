import { EmptyState } from '../components/ui';
import { SCREEN_CONTRACTS } from '../screenContracts.generated';
import type { ScreenId } from '../routes';

/* Route stub: screens that are registered but whose data wiring lands in a later
   work package render this explicit unavailable state - never mock data. The shell
   renders the title, breadcrumb and screen contract. */
export function Stub({ screenId }: { screenId: ScreenId }) {
  const wps = SCREEN_CONTRACTS[screenId].wps;
  return <section className="panel stub-panel">
    <EmptyState title="Arrives in a later work package"
      detail={`The screen exists in the register${wps.length ? ` (${wps.join(', ')})` : ''}; its data and calculations are not implemented yet.`} />
  </section>;
}
