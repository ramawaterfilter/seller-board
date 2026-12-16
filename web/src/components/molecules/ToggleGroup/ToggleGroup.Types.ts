export interface ToggleGroupProps<T extends string> {
  /** Accessible name of the group, e.g. "P&L view". */
  label: string;
  value: T;
  options: [value: T, text: string][];
  onChange: (value: T) => void;
}
