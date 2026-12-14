export function ViewTabs({ tabs, active, onSelect }: {
  tabs: string[]; active: string; onSelect: (tab: string) => void;
}) {
  return <div className="view-tabs" role="tablist" aria-label="Views">
    {tabs.map(tab => <button key={tab} type="button" role="tab"
      aria-selected={tab === active}
      className={`view-tab${tab === active ? ' active' : ''}`}
      onClick={() => onSelect(tab)}>{tab}</button>)}
  </div>;
}
