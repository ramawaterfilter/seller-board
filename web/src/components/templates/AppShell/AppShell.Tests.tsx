import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, describe, expect, it } from 'vitest';
import { ROUTES, type ScreenId } from '../../../routes';
import { SCREEN_CONTRACTS } from '../../../screenContracts.generated';
import { isReporting, moduleTag, releaseTag, screenTitle, tabLabel, tabsFor } from '../../../config/nav';
import { EMPTY_DIRECTORY } from '../../../hooks/useWorkspaceDirectory';
import { DataQualityBar } from '../../organisms/DataQualityBar';
import { Tabs } from '../../molecules/Tabs';
import { CommandPalette } from '../../organisms/CommandPalette';
import { ReportFilters } from '../../organisms/ReportFilters';
import { ScreenContractDrawer } from '../../organisms/ScreenContractDrawer';
import { Sidebar } from '../../organisms/Sidebar';
import { TopBar } from '../../organisms/TopBar';
import { AppShell } from '.';

afterEach(cleanup);
const noop = () => undefined;

/** The App composition in preview (no workspace, no network). */
function renderShell(id: ScreenId) {
  const tabs = tabsFor(id);
  const meta = SCREEN_CONTRACTS[id];
  return render(<AppShell
    sidebar={<Sidebar screen={id} workspaceName="SYNTH Workspace" preview go={noop} onSearch={noop} />}
    topBar={<TopBar directory={EMPTY_DIRECTORY} workspaceName="SYNTH Workspace" preview theme={null} onSearch={noop}
      onSwitchWorkspace={noop} onMyAccess={noop} onLogout={noop} signingOut={false} />}
    banner="Interface preview · No account access or business data"
    heading={{ module: moduleTag(id), title: screenTitle(id), description: ROUTES[id].name,
      release: meta?.releases.length ? releaseTag(id) : undefined }}
    actions={<ScreenContractDrawer screen={id} />}
    tabs={tabs && <Tabs label="Related screens" tabs={tabs.map(t => ({ id: t, label: tabLabel(t) }))} active={id} onSelect={noop} />}
    filters={isReporting(id) && <ReportFilters directory={EMPTY_DIRECTORY} />}
    quality={<DataQualityBar workspace="" preview onSessionExpired={noop} go={noop} note="Preview" />}
    footnote="Missing data is never shown as zero"
    overlays={<CommandPalette open={false} onOpen={noop} onClose={noop} onPick={noop} />}>
    <p>page body</p></AppShell>);
}

describe('shell rendering', () => {
  it('shows breadcrumb, title, related tabs, filters and the screen contract', () => {
    renderShell('SCR-021');
    expect(screen.getByRole('heading', { level: 1, name: 'COGS batches' })).toBeDefined();
    expect(screen.getByRole('tab', { name: 'COGS batches', selected: true })).toBeDefined();
    expect(screen.getByRole('button', { name: /Products & COGS/ }).getAttribute('aria-current')).toBe('page');
    expect(screen.queryByLabelText('Report filters')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /Screen contract/ }));
    expect(screen.getByText(SCREEN_CONTRACTS['SCR-021'].features.join(', '))).toBeDefined();
  });

  it('reporting screens get the store, period and currency filters', () => {
    renderShell('SCR-013');
    expect(screen.getByLabelText('Report filters')).toBeDefined();
    expect(screen.getByLabelText('Reporting period')).toBeDefined();
  });

  for (const theme of ['light', 'dark'] as const) {
    it(`passes axe in ${theme} theme`, async () => {
      document.documentElement.dataset.theme = theme;
      const { container } = renderShell('SCR-120');
      const results = await axe.run(container);
      expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
      delete document.documentElement.dataset.theme;
    });
  }
});

describe('templates/AppShell', () => {
  it('renders each slot in place and omits the heading on non-register pages', () => {
    render(<AppShell sidebar={<nav aria-label="side" />} topBar={<header>top</header>} footnote="foot"
      overlays={<div role="dialog" aria-label="overlay" />}><p>body</p></AppShell>);
    expect(screen.getByRole('navigation', { name: 'side' })).toBeDefined();
    expect(screen.getByRole('main').textContent).toContain('body');
    expect(screen.getByText('foot')).toBeDefined();
    expect(screen.getByRole('dialog', { name: 'overlay' })).toBeDefined();
    expect(screen.queryByRole('heading', { level: 1 })).toBeNull();
    expect(screen.getByRole('link', { name: 'Skip to content' }).getAttribute('href')).toBe('#main');
  });
});
