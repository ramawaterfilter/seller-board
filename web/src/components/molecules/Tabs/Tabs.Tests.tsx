import { fireEvent, render, screen } from '@testing-library/react';
import axe from 'axe-core';
import { describe, expect, it, vi } from 'vitest';
import { Tabs } from '.';

const TABS = [{ id: 'jobs', label: 'Sync jobs' }, { id: 'fresh', label: 'Freshness' }] as const;

describe('molecules/Tabs', () => {
  it('marks the active tab, wires panels and selects on click', async () => {
    const onSelect = vi.fn();
    const { container } = render(<><Tabs label="Diagnostics views" tabs={TABS} active="jobs" onSelect={onSelect} idPrefix="d" />
      <div role="tabpanel" id="d-panel-jobs" aria-labelledby="d-tab-jobs">Jobs</div></>);
    const tab = screen.getByRole('tab', { name: 'Sync jobs' });
    expect(tab.getAttribute('aria-selected')).toBe('true');
    expect(tab.getAttribute('aria-controls')).toBe('d-panel-jobs');
    expect(screen.getByRole('tablist', { name: 'Diagnostics views' })).toBeDefined();
    fireEvent.click(screen.getByRole('tab', { name: 'Freshness' }));
    expect(onSelect).toHaveBeenCalledWith('fresh');
    expect((await axe.run(container)).violations.map(v => v.id)).toEqual([]);
  });
});
