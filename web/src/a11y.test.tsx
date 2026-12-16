import { cleanup, render } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, describe, expect, it } from 'vitest';
import { Badge, Brand, Button, Checkbox, IconButton, Input, Money, Select, When } from './components/atoms';
import { Field, MorePopover, Notice, Tabs, ThemeToggle, ToggleGroup } from './components/molecules';
import { DataQualityBar, DataTable, Dialog } from './components/organisms';
import { EmptyState, ErrorState } from './components/templates';

afterEach(cleanup);

const PRIMITIVES: [string, JSX.Element][] = [
  ['Button', <Button>Save</Button>],
  ['IconButton', <IconButton label="Close" icon={<span aria-hidden="true">x</span>} />],
  ['Input', <Input aria-label="Store name" />],
  ['Select', <Select aria-label="Channel"><option>amazon</option></Select>],
  ['Checkbox', <Checkbox label="Include archived" />],
  ['Money', <Money value="1234.5000" currency="INR" />],
  ['Badge', <Badge tone="warning" label="STALE" />],
  ['When', <When value="2026-12-16T10:24:00+00:00" tz="Asia/Kolkata" />],
  ['Brand', <Brand />],
  ['Field', <Field label="SKU">{p => <Input {...p} />}</Field>],
  ['Notice', <Notice tone="warning">41 products sold without a cost batch</Notice>],
  ['Tabs', <><Tabs label="Views" idPrefix="a" tabs={[{ id: 'tiles', label: 'Tiles' }, { id: 'chart', label: 'Chart' }]}
    active="tiles" onSelect={() => undefined} /><div role="tabpanel" id="a-panel-tiles" aria-labelledby="a-tab-tiles">Tiles</div></>],
  ['ToggleGroup', <ToggleGroup label="P&L view" value="compat" onChange={() => undefined}
    options={[['compat', 'Compat mode'], ['cm', 'Contribution']]} />],
  ['ThemeToggle', <ThemeToggle theme="dark" toggle={() => undefined} />],
  ['MorePopover', <MorePopover label="More · P&L"><p>Net sales</p></MorePopover>],
  ['DataTable', <DataTable caption="Stores" rowKey={r => r.name} columns={[{ key: 'name', header: 'Name', rowHeader: true,
    cell: (r: { name: string }) => r.name }]} rows={[{ name: 'SYNTH Store' }]} />],
  ['DataQualityBar', <DataQualityBar workspace="" preview onSessionExpired={() => undefined} go={() => undefined}
    note="Sign in to see source freshness" />],
  ['EmptyState', <EmptyState title="Nothing yet" detail="Add the first record." />],
  ['ErrorState', <ErrorState message="Could not load." retry={() => undefined} />],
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
