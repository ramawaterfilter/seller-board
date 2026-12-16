import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { MetricLine, MetricTile } from './MetricTile.Component';

describe('molecules/MetricTile', () => {
  it('is a region named by its heading, with lead and row figures', () => {
    render(<MetricTile title="Total" meta="All accounts" collapsible actions={<button type="button">Open</button>}>
      <MetricLine label="Sales" value="₹10.00" detail="+5.0% vs prior" describedBy="src" />
      <MetricLine variant="row" label="Orders" value={7} emphasis />
    </MetricTile>);
    const tile = screen.getByRole('region', { name: 'Total' });
    expect(within(tile).getByRole('heading', { name: 'Total' })).toBeTruthy();
    expect(within(tile).getByText('₹10.00').tagName).toBe('STRONG');
    expect(within(tile).getByText('₹10.00').getAttribute('aria-describedby')).toBe('src');
    expect(within(tile).getByText('+5.0% vs prior')).toBeTruthy();
    expect(tile.querySelector('details[open]')).not.toBeNull();
  });

  it('takes an explicit region label', () => {
    render(<MetricTile title="Today" tone="today" label="Today profit metrics"><MetricLine label="Orders" value={1} /></MetricTile>);
    expect(screen.getByRole('region', { name: 'Today profit metrics' })).toBeTruthy();
  });
});
