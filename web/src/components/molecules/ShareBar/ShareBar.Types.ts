export interface ShareSegment {
  key: string;
  /** Width in percent (0..100), presentation only; derived from a server ratio string. */
  percent: number;
  /** Chart colour 1..5; defaults to the segment position. */
  color?: 1 | 2 | 3 | 4 | 5;
}

export interface ShareBarProps {
  segments: ShareSegment[];
}
