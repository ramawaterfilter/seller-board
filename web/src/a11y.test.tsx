import { cleanup, render } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, describe, expect, it } from 'vitest';
import { Button } from './components/ui/Button';
import { ChannelChips } from './components/ui/ChannelChips';
import { DataQualityBarSlot } from './components/ui/DataQualityBarSlot';
import { Dialog } from './components/ui/Dialog';
import { EmptyState } from './components/ui/EmptyState';
import { EntitySwitch } from './components/ui/EntitySwitch';
import { ErrorState } from './components/ui/ErrorState';
import { Input } from './components/ui/Input';
import { Money } from './components/ui/Money';
import { Select } from './components/ui/Select';
import { StatusBadge } from './components/ui/StatusBadge';
import { Table } from './components/ui/Table';
import { Tile } from './components/ui/Tile';
import { ViewTabs } from './components/ui/ViewTabs';

afterEach(cleanup);

const PRIMITIVES: [string, JSX.Element][] = [
  ['Button', <Button>Save</Button>],
  ['Input', <Input aria-label="Store name" />],
  ['Select', <Select aria-label="Channel"><option>amazon</option></Select>],
  ['Money', <Money value="1234.5000" currency="INR" />],
  ['StatusBadge', <StatusBadge tone="warning" label="STALE" />],
  ['EmptyState', <EmptyState title="Nothing yet" detail="Add the first record." />],
  ['ErrorState', <ErrorState message="Could not load." retry={() => undefined} />],
  ['Table', <Table caption="Stores" head={<tr><th scope="col">Name</th></tr>}>
    <tr><td>SYNTH Store</td></tr></Table>],
  ['Tile', <Tile label="Today" value="₹1.00" tone="today" onClick={() => undefined} />],
  ['ViewTabs', <ViewTabs tabs={['Tiles', 'Chart']} active="Tiles" onSelect={() => undefined} />],
  ['ChannelChips', <ChannelChips active="" onSelect={() => undefined} />],
  ['EntitySwitch', <EntitySwitch active="India" onSelect={() => undefined} />],
  ['DataQualityBarSlot', <DataQualityBarSlot flags={[{ code: 'STALE', count: 1 }]} />],
  ['Dialog', <Dialog open title="Lineage" onClose={() => undefined}><p>detail</p></Dialog>],
];

async function violationsOf(node: HTMLElement): Promise<string[]> {
  const results = await axe.run(node);
  return results.violations.map(violation => `${violation.id}: ${violation.help}`);
}

describe('axe-core accessibility baseline (WP-02)', () => {
  for (const theme of ['light', 'dark'] as const) {
    it(`every primitive passes axe in ${theme} theme`, async () => {
      document.documentElement.dataset.theme = theme;
      for (const [name, element] of PRIMITIVES) {
        const { container } = render(element);
        const violations = await violationsOf(container);
        expect(violations, `${name} (${theme})`).toEqual([]);
        cleanup();
      }
      delete document.documentElement.dataset.theme;
    });
  }
});
