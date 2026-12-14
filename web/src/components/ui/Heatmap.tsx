export interface HeatCell { id: string; label: string; text: string; level: 0 | 1 | 2 | 3 | 4 }

/* Colour-blind safe: every cell shows its value as text; the tint is a
   decoration from the token palette only (classes in design/app.css). */
export function Heatmap({ cells, caption }: { cells: HeatCell[]; caption: string }) {
  return <div className="table-scroll">
    <table className="heatmap">
      <caption className="sr-only">{caption}</caption>
      <tbody>
        <tr>{cells.map(cell => <td key={cell.id} className={`heat-${cell.level}`}
          title={cell.label}>{cell.text}</td>)}</tr>
      </tbody>
    </table>
  </div>;
}
