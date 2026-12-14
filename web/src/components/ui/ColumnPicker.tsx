export interface PickableColumn { id: string; label: string; visible: boolean }

export function ColumnPicker({ columns, onToggle }: {
  columns: PickableColumn[]; onToggle: (id: string) => void;
}) {
  return <div className="filter-actions" role="group" aria-label="Columns">
    {columns.map(column => <label key={column.id} className="tiny">
      <input type="checkbox" checked={column.visible}
        onChange={() => onToggle(column.id)} /> {column.label}</label>)}
  </div>;
}
