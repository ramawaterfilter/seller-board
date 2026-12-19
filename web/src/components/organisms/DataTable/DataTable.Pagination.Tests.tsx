import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { DataTable } from './DataTable.Component';

afterEach(cleanup);

type Row = { id: string };
const rows = (n: number): Row[] => Array.from({ length: n }, (_, i) => ({ id: `R${i + 1}` }));
const columns = [{ key: 'id', header: 'Id', rowHeader: true, cell: (r: Row) => r.id }];
const bodyRows = () => within(screen.getByRole('table')).getAllByRole('row').slice(1);

describe('DataTable pagination (owner request 2026-12-19)', () => {
  it('pages lists longer than 20 rows in 20 / 50 / 100', () => {
    render(<DataTable caption="Things" columns={columns} rows={rows(130)} rowKey={r => r.id} />);
    expect(bodyRows()).toHaveLength(20);
    expect(screen.getByText('1–20 of 130')).toBeDefined();
    fireEvent.click(screen.getByRole('button', { name: 'Next page, Things' }));
    expect(bodyRows()[0].textContent).toBe('R21');
    fireEvent.change(screen.getByRole('combobox', { name: 'Rows per page, Things' }), { target: { value: '100' } });
    expect(bodyRows()).toHaveLength(100);  // back to page 1 at the new size
    fireEvent.click(screen.getByRole('button', { name: 'Next page, Things' }));
    expect(screen.getByText('101–130 of 130')).toBeDefined();
    expect((screen.getByRole('button', { name: 'Next page, Things' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('shows no pager for short lists or when the screen pages itself', () => {
    const { rerender } = render(<DataTable caption="Short" columns={columns} rows={rows(20)} rowKey={r => r.id} />);
    expect(screen.queryByRole('combobox')).toBeNull();
    rerender(<DataTable caption="Own" columns={columns} rows={rows(60)} rowKey={r => r.id} paginate={false} />);
    expect(bodyRows()).toHaveLength(60);
    expect(screen.queryByRole('combobox')).toBeNull();
  });
});
