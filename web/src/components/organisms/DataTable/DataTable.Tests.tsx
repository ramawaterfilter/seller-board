import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { DataTable } from './DataTable.Component';

const columns = [
  { key: 'sku', header: 'SKU', cell: (r: { sku: string; units: number }) => r.sku, rowHeader: true },
  { key: 'units', header: 'Units', cell: (r: { sku: string; units: number }) => r.units, align: 'right' as const },
];

describe('organisms/DataTable', () => {
  it('renders rows with a row header and right-aligned numbers', () => {
    render(<DataTable caption="Products" columns={columns} rows={[{ sku: 'B0SYNTH001', units: 3 }]} rowKey={r => r.sku} />);
    expect(screen.getByRole('table', { name: 'Products' })).toBeTruthy();
    expect(screen.getByRole('rowheader', { name: 'B0SYNTH001' })).toBeTruthy();
    expect(screen.getByRole('cell', { name: '3' }).className).toContain('tabular-nums');
  });
  it('shows loading and empty states', () => {
    const { rerender } = render(<DataTable caption="P" columns={columns} rows={[]} rowKey={r => r.sku} loading />);
    expect(screen.getByRole('status').textContent).toBe('Loading…');
    rerender(<DataTable caption="P" columns={columns} rows={[]} rowKey={r => r.sku} empty={{ title: 'No products', detail: 'Sync a store' }} />);
    expect(screen.getByText('No products')).toBeTruthy();
  });
});
