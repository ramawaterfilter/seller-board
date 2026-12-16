/* Layer: organisms > RegionTileMap. Purpose: the regional tile cartogram (SCR-014): equal-sized
   positions, not borders. Tint follows the absolute value (accent positive, chart-5 negative); an
   unknown amount has a dotted outline and an empty region a dashed one, so pattern, not colour
   alone, carries the state; every tile names its value. */
import { cx } from '../../../utils/cx';
import type { RegionTileMapProps, TileHeat } from './RegionTileMap.Types';

const POS = ['bg-surface', 'bg-accent/15', 'bg-accent/30', 'bg-accent/50', 'bg-accent/70'];
const NEG = ['bg-surface', 'bg-chart-5/20', 'bg-chart-5/35', 'bg-chart-5/50', 'bg-chart-5/70'];

const tint = (heat: TileHeat) => heat === 'empty' ? 'border-dashed bg-transparent text-muted cursor-default'
  : heat === 'unavailable' ? 'border-dotted border-line-strong bg-surface-alt' : (heat.negative ? NEG : POS)[heat.level];
const code = (heat: TileHeat) => typeof heat === 'string' ? heat : `${heat.negative ? 'neg-' : ''}${heat.level}`;

export function RegionTileMap({ tiles, selected, onSelect }: RegionTileMapProps) {
  const cols = Math.max(1, ...tiles.map(t => t.col + 1));
  // Inline grid template / positions: the cartogram coordinates are data, not design values.
  return <div className="my-3 grid gap-1 overflow-x-auto" style={{ gridTemplateColumns: `repeat(${cols}, 3rem)` }}>
    {tiles.map(t => <button key={t.key} type="button" data-heat={code(t.heat)} disabled={t.heat === 'empty'}
      aria-pressed={selected === t.key} aria-label={t.label} onClick={() => onSelect(t.key)}
      style={{ gridColumn: t.col + 1, gridRow: t.row + 1 }}
      className={cx('size-12 rounded-md border border-line p-0 text-xs font-medium text-text transition-colors duration-150 ease-standard',
        'focus-visible:outline-2 focus-visible:outline-accent aria-pressed:outline-2 aria-pressed:outline-offset-1 aria-pressed:outline-accent',
        tint(t.heat))}>{t.code}</button>)}
  </div>;
}
