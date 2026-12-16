export interface TabItem<T extends string = string> {
  id: T;
  label: string;
}

export interface TabsProps<T extends string = string> {
  /** Accessible name of the tab list. */
  label: string;
  tabs: readonly TabItem<T>[];
  active: T;
  onSelect: (id: T) => void;
  /** Wires each tab to its panel: tab id `${idPrefix}-tab-${id}`, aria-controls `${idPrefix}-panel-${id}`. */
  idPrefix?: string;
}
