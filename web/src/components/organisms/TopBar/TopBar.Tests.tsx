import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { FilterContext } from '../../../hooks/useReportFilter';
import { EMPTY_DIRECTORY } from '../../../hooks/useWorkspaceDirectory';
import { DEFAULT_FILTER } from '../../../utils/reportFilter';
import { TopBar } from '.';

afterEach(cleanup);

const directory = {
  ...EMPTY_DIRECTORY, demo: true,
  entities: [{ id: 'e1', name: 'SYNTH Entity', country: 'IN', active: true }],
  stores: [{ id: 's1', name: 'SYNTH Shop', channel: 'shopify', market: 'IN', currency: 'INR', active: true, legal_entity_id: 'e1' }],
};

describe('organisms/TopBar', () => {
  it('sets entity and channel filters, shows the data mode and wires the actions', () => {
    const setFilter = vi.fn(), onSearch = vi.fn(), onLogout = vi.fn(), onSwitchWorkspace = vi.fn();
    render(<FilterContext.Provider value={{ filter: DEFAULT_FILTER, setFilter }}>
      <TopBar directory={directory} workspaceName="SYNTH Workspace" preview={false} theme={null} onSearch={onSearch}
        onSwitchWorkspace={onSwitchWorkspace} onMyAccess={() => undefined} onLogout={onLogout} signingOut={false} />
    </FilterContext.Provider>);
    fireEvent.change(screen.getByLabelText('Entity'), { target: { value: 'e1' } });
    expect(setFilter).toHaveBeenCalledWith({ entity: 'e1', store: '' });
    expect(screen.getByRole('option', { name: 'Shopify' })).toBeDefined();
    expect(screen.getByRole('option', { name: 'B2B' })).toBeDefined();
    expect(screen.getByText('Demo · read only')).toBeDefined();
    fireEvent.click(screen.getByRole('button', { name: 'Search screens' }));
    fireEvent.click(screen.getByRole('button', { name: 'SYNTH Workspace' }));
    fireEvent.click(screen.getByRole('button', { name: 'Sign out' }));
    expect([onSearch, onSwitchWorkspace, onLogout].map(f => f.mock.calls.length)).toEqual([1, 1, 1]);
  });

  it('preview hides the workspace switch and offers exit', () => {
    render(<TopBar directory={EMPTY_DIRECTORY} workspaceName="x" preview theme={null} onSearch={() => undefined}
      onSwitchWorkspace={() => undefined} onMyAccess={() => undefined} onLogout={() => undefined} signingOut />);
    expect(screen.queryByRole('button', { name: 'x' })).toBeNull();
    expect((screen.getByRole('button', { name: 'Exit preview' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByRole('button', { name: 'Send feedback' })).toBeNull();
  });

  it('opens the mail link from the Feedback button when one is configured', () => {
    const assign = vi.fn();
    vi.stubGlobal('location', { ...window.location, assign });
    render(<TopBar directory={EMPTY_DIRECTORY} workspaceName="x" preview={false} theme={null} onSearch={() => undefined}
      onSwitchWorkspace={() => undefined} onMyAccess={() => undefined} onLogout={() => undefined} signingOut={false}
      feedbackHref="mailto:feedback@example.test?subject=RCI" />);
    fireEvent.click(screen.getByRole('button', { name: 'Send feedback' }));
    expect(assign).toHaveBeenCalledWith('mailto:feedback@example.test?subject=RCI');
    vi.unstubAllGlobals();
  });
});
