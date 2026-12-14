export function GroupBy({ fields, value, onChange, label = 'Group by' }: {
  fields: string[]; value: string; onChange: (field: string) => void; label?: string;
}) {
  return <label className="tiny">{label}
    <select className="group-by" value={value} onChange={event => onChange(event.target.value)}>
      {fields.map(field => <option key={field} value={field}>{field}</option>)}
    </select></label>;
}
