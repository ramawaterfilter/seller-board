import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ReportTable } from './ReportTable.Component';
import type { ReportColumn } from './ReportTable.Types';

interface Row { id: string; label: string; v: string }
const COLS: ReportColumn<Row>[] = [
  { key: 'label', header: 'Line', rowHeader: true, cell: r => r.label },
  { key: 'v', header: 'Value', align: 'right', cell: r => r.v, heat: r => (r.id === 'a' ? 4 : null) },
];
const ROWS: Row[] = [{ id: 'a', label: 'Sales', v: '10' }, { id: 't', label: 'Net profit', v: '3' }];

describe('organisms/ReportTable', () => {
  it('renders total rows, heat tints and a detail row', () => {
    render(<ReportTable caption="P&L" columns={COLS} rows={ROWS} rowKey={r => r.id}
      rowTone={r => (r.id === 't' ? 'total' : undefined)} detail={r => (r.id === 'a' ? 'Orders for Sales' : null)} />);
    const table = screen.getByRole('table', { name: 'P&L' });
    expect(within(table).getByRole('rowheader', { name: 'Net profit' }).closest('tr')!.getAttribute('data-tone')).toBe('total');
    expect(within(table).getByText('10').className).toContain('bg-accent/60');
    expect(within(table).getByText('Orders for Sales').getAttribute('colspan')).toBe('2');
  });

  it('shows loading and empty rows', () => {
    const { rerender } = render(<ReportTable caption="T" columns={COLS} rows={[]} rowKey={r => r.id} loading />);
    expect(screen.getByRole('status').textContent).toBe('Loading…');
    rerender(<ReportTable caption="T" columns={COLS} rows={[]} rowKey={r => r.id} empty={{ title: 'No records' }} />);
    expect(screen.getByText('No records')).toBeTruthy();
  });
});
