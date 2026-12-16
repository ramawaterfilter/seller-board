import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { FilterContext } from '../../../hooks/useReportFilter';
import { EMPTY_DIRECTORY } from '../../../hooks/useWorkspaceDirectory';
import { DEFAULT_FILTER, filterQuery, parseFilter, type ReportFilter } from '../../../utils/reportFilter';
import { ReportFilters } from '.';

afterEach(cleanup);

describe('report filter lives in the URL query', () => {
  it('round-trips and omits defaults', () => {
    const filter = { ...DEFAULT_FILTER, entity: 'e1', channel: 'shopify', period: 'custom', from: '2026-10-01', to: '2026-10-12' };
    expect(parseFilter(filterQuery(filter))).toEqual(filter);
    expect(filterQuery(DEFAULT_FILTER)).toBe('');
  });

  it('falls back to defaults for unknown periods and incomplete custom ranges', () => {
    expect(parseFilter('?period=forever').period).toBe('mtd');
    expect(parseFilter('?period=custom&from=2026-10-01')).toMatchObject({ period: 'mtd', from: '', to: '' });
    expect(parseFilter('?period=mtd&from=2026-10-01')).toMatchObject({ from: '', to: '' });
  });
});

const directory = {
  ...EMPTY_DIRECTORY, reportingCurrency: 'INR',
  stores: [
    { id: 's1', name: 'SYNTH Shop', channel: 'shopify', market: 'IN', currency: 'INR', active: true, legal_entity_id: 'e1' },
    { id: 's2', name: 'SYNTH UK', channel: 'amazon', market: 'UK', currency: 'GBP', active: true, legal_entity_id: 'e2' },
  ],
};
function renderFilters(filter: ReportFilter, setFilter = vi.fn()) {
  render(<FilterContext.Provider value={{ filter, setFilter }}><ReportFilters directory={directory} /></FilterContext.Provider>);
  return setFilter;
}

describe('organisms/ReportFilters', () => {
  it('scopes stores and currencies to the entity, and resets the range on a period change', () => {
    const setFilter = renderFilters({ ...DEFAULT_FILTER, entity: 'e1' });
    expect(screen.getByRole('option', { name: 'SYNTH Shop · IN' })).toBeDefined();
    expect(screen.queryByRole('option', { name: 'SYNTH UK · UK' })).toBeNull();
    expect(screen.getByRole('option', { name: 'INR (workspace)' })).toBeDefined();
    expect(screen.queryByLabelText('From')).toBeNull();
    fireEvent.change(screen.getByLabelText('Reporting period'), { target: { value: 'custom' } });
    expect(setFilter).toHaveBeenCalledWith({ period: 'custom', from: '', to: '' });
  });

  it('shows the date range for a custom period', () => {
    renderFilters({ ...DEFAULT_FILTER, period: 'custom', from: '2026-10-01', to: '2026-10-12' });
    expect(screen.getByLabelText('To').getAttribute('min')).toBe('2026-10-01');
    expect(screen.getByRole('option', { name: 'GBP' })).toBeDefined();
  });
});
