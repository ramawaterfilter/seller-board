/* Entity switch (visual parity U1): markets then Consolidated; replaces the
   account switcher. Labels are UI copy, values are stable keys. */
export const DEFAULT_ENTITIES = ['India', 'UK', 'US', 'EU', 'Consolidated'];

export function EntitySwitch({ active, onSelect, entities = DEFAULT_ENTITIES }: {
  active: string; onSelect: (entity: string) => void; entities?: string[];
}) {
  return <div className="workspace-switch" role="group" aria-label="Entity">
    {entities.map(entity => <button key={entity} type="button"
      className={`workspace-card${active === entity ? ' selected' : ''}`}
      aria-pressed={active === entity}
      onClick={() => onSelect(entity)}>{entity}</button>)}
  </div>;
}
