import type { ReactNode } from 'react';

export function Tile({ label, value, detail, tone, active, onClick }: {
  label: string;
  value?: ReactNode;
  detail?: ReactNode;
  tone?: 'today' | 'yesterday' | 'mtd' | 'forecast' | 'lastmonth';
  active?: boolean;
  onClick?: () => void;
}) {
  const cls = ['period-tile', tone ? `tile-${tone}` : '', active ? 'selected-period' : '']
    .filter(Boolean).join(' ');
  if (onClick) {
    return <button type="button" className={cls} onClick={onClick} aria-pressed={active ?? false}>
      <span className="tile-heading">{label}</span>
      {value !== undefined && <strong className="numeric">{value}</strong>}
      {detail !== undefined && <span className="tiny muted">{detail}</span>}
    </button>;
  }
  return <div className={cls}>
    <span className="tile-heading">{label}</span>
    {value !== undefined && <strong className="numeric">{value}</strong>}
    {detail !== undefined && <span className="tiny muted">{detail}</span>}
  </div>;
}
