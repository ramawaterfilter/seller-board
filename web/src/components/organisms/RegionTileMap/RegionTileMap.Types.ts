/** `empty`: no matching records; `unavailable`: records but the amount is unknown; otherwise a tint 0..4. */
export type TileHeat = 'empty' | 'unavailable' | { level: 0 | 1 | 2 | 3 | 4; negative: boolean };

export interface MapTile {
  key: string;
  /** Zero-based grid position of the equal-area cartogram. */
  col: number;
  row: number;
  /** Short visible code, e.g. "KA". */
  code: string;
  /** Accessible name: region and its value or state. */
  label: string;
  heat: TileHeat;
}

export interface RegionTileMapProps {
  tiles: MapTile[];
  selected: string | null;
  onSelect: (key: string) => void;
}
