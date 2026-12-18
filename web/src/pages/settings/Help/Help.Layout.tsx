import { useEffect, useState } from 'react';
import { ArrowLeft } from 'lucide-react';
import { Button, Input, Select, Text } from '../../../components/atoms';
import { Field, Panel } from '../../../components/molecules';
import { EmptyState, ErrorState } from '../../../components/templates';
import { useApiGet } from '../../../hooks/useApiGet';
import type { Calc, HelpProps } from './Help.Types';

/* SCR-116 Help (all roles; REQ-155). Original glossary wording plus the calculation catalogue served
   by GET /help/calculations. A #CALC-xxx hash scrolls to and focuses that calculation. */
const TERMS: [string, string, string?][] = [
  ['Sales', 'What buyers paid for products in the period, before any costs. Facilitator-collected tax is not part of it.', 'CALC-001'],
  ['Units', 'The number of product pieces sold. A bundle counts as the units of its listing, not of its parts.'],
  ['Orders', 'Distinct customer orders in the period. Each order belongs to exactly one channel.'],
  ['Refunds / Returns', 'Money given back to buyers and the products that came back. Refunded principal is deducted only once.', 'CALC-004'],
  ['Advertising cost', 'Ad spend read from each ad account. Each account uses one spend source, so spend is never counted twice.', 'CALC-079'],
  ['Shipping costs', 'What it cost to send orders to buyers, from shipping profiles until the courier invoice replaces the estimate.', 'CALC-020'],
  ['Pick & pack', 'Warehouse handling cost per order or unit, taken from your fulfilment profiles.', 'CALC-021'],
  ['Payment fees', 'Charges taken by payment gateways for collecting the money. Actual charges replace estimates.', 'CALC-022'],
  ['Cost of goods', 'The landed cost of the units sold, taken from your cost batches. When no cost exists it shows as missing, not zero.', 'CALC-007'],
  ['Tax', 'Output tax you owe on sales under the marketplace tax regime. Without a known regime the tax line stays empty.', 'CALC-052'],
  ['Gross profit', 'Sales less refunds, fees and cost of goods, before advertising and expenses.', 'CALC-010'],
  ['Indirect expenses', 'Overheads such as rent or software, spread over the periods they cover.', 'CALC-024'],
  ['Variable expenses', 'Costs that move with activity, for example a percentage of sales or an amount per order.', 'CALC-091'],
  ['Net profit', 'What remains after every cost, advertising and expense has been taken off sales.', 'CALC-013'],
  ['Margin', 'Profit divided by sales for the same period, computed from the totals rather than averaged.', 'CALC-014'],
  ['ROI', 'Net profit divided by cost of goods: what each unit of stock investment returned.', 'CALC-015'],
  ['TACOS', 'Advertising cost as a share of total sales, including sales that did not come from ads.', 'CALC-030'],
  ['Blended ROAS', 'Total sales divided by total ad spend across every channel.', 'CALC-059'],
  ['Blended POAS', 'Profit before ads divided by total ad spend: how much profit each unit of spend supports.', 'CALC-059'],
  ['AOV', 'Average order value: sales divided by the number of orders.', 'CALC-017'],
  ['% Refunds', 'Refunded units as a share of units sold in the period.', 'CALC-053'],
  ['Sellable returns', 'The share of returned units that went back into stock in saleable condition.', 'CALC-054'],
  ['Days of stock', 'How many days current stock lasts at the recent sales pace, adjusted for days out of stock.', 'CALC-038'],
  ['Channel', 'Where a sale happened, such as Amazon, Shopify or B2B. No order counts in two channels.', 'CALC-047'],
  ['Entity', 'A legal business or market unit whose figures are reported in its own currency.'],
  ['Consolidated', 'All entities added together in one currency, with sales between your own entities removed.', 'CALC-101'],
  ['B2B', 'Sales to business customers recorded on invoices you enter or import here.', 'CALC-095'],
  ['Place of supply', 'The state or country the supply is taxed in; it decides whether GST splits into CGST and SGST.', 'CALC-094'],
  ['Credit note', 'A document that reduces a posted invoice. Posted invoices are never edited; corrections use credit notes.'],
  ['Receivables', 'Money B2B customers still owe you, grouped by how long it has been due.', 'CALC-098'],
  ['Contribution view', 'A profit layout that subtracts costs in stages so you can see the contribution before and after advertising.', 'CALC-011'],
  ['Compat mode', 'A profit layout arranged like the reports many sellers already know. Its net profit always equals the contribution view.', 'CALC-051'],
  ['Lineage', 'The trail behind a number: the calculation, its inputs and the source records it came from.'],
  ['Completeness', 'Whether every source needed for a figure has delivered data for the period.'],
  ['Stale', 'A source that has not updated within the expected time. Its last values are kept, never replaced by zero.', 'CALC-013'],
];
TERMS.sort((a, b) => a[0].localeCompare(b[0]));

function focusHash() {
  const id = decodeURIComponent(window.location.hash.slice(1));
  if (!/^CALC-\d{3}$/.test(id)) return;
  const article = document.getElementById(id);
  article?.scrollIntoView?.({ block: 'start' });
  article?.querySelector<HTMLElement>('h3')?.focus();
}

export function Help(p: HelpProps) {
  const calcs = useApiGet<{ register_version: string; items: Calc[] }>(p.preview ? null : '/help/calculations', p.workspace, p.onSessionExpired);
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('all');
  useEffect(() => { if (calcs.data) focusHash(); }, [calcs.data]);
  useEffect(() => {
    window.addEventListener('hashchange', focusHash);
    return () => window.removeEventListener('hashchange', focusHash);
  }, []);

  const q = query.trim().toLowerCase();
  const terms = category === 'calcs' ? [] : TERMS.filter(([t, d, c]) => !q || `${t} ${d} ${c ?? ''}`.toLowerCase().includes(q));
  const items = category === 'terms' ? [] : (calcs.data?.items ?? [])
    .filter(c => !q || `${c.id} ${c.name} ${c.formula}`.toLowerCase().includes(q))
    .sort((a, b) => a.id.localeCompare(b.id));

  return <div className="flex flex-col gap-4">
    <div className="flex flex-wrap items-end gap-3">
      {window.history.length > 1 && <Button variant="secondary" icon={<ArrowLeft size={16} aria-hidden="true" />}
        onClick={() => window.history.back()}>Back</Button>}
      {/* Labelled like Category beside it, so both controls share one baseline. */}
      <Field label="Search help" className="max-w-sm grow">{f => <Input {...f} type="search"
        placeholder="Search terms and calculations" value={query} onChange={e => setQuery(e.target.value)} />}</Field>
      <Field label="Category" className="w-40">{f => <Select {...f} value={category} onChange={e => setCategory(e.target.value)}>
        <option value="all">All</option><option value="terms">Terms</option><option value="calcs">Calculations</option></Select>}</Field>
    </div>
    {category !== 'calcs' && <Panel title="Glossary">
      {terms.length ? <dl className="m-0 flex flex-col gap-3">{terms.map(([t, d, c]) => <div key={t} className="flex flex-col gap-1">
        <dt><Text weight="medium">{t}</Text></dt>
        <dd className="m-0"><Text>{d}{c && <> See <a href={`#${c}`}><Text tone="accent">{c}</Text></a>.</>}</Text></dd></div>)}</dl>
        : <Text tone="muted">No terms match “{query}”</Text>}
    </Panel>}
    {category !== 'terms' && <Panel title="Calculations"
      description={calcs.data && <Text size="xs" tone="muted">Register {calcs.data.register_version}</Text>}>
      <div className="flex flex-col gap-4">
        {calcs.error && <ErrorState message={calcs.error} retry={calcs.retry} />}
        {p.preview && <EmptyState title="Preview shows the glossary only" detail="Sign in to read the calculation catalogue." />}
        {calcs.loading && <div role="status"><Text tone="muted">Loading calculations…</Text></div>}
        {items.map(c => <article key={c.id} id={c.id} aria-labelledby={`${c.id}-h`} className="flex flex-col gap-1">
          <h3 id={`${c.id}-h`} tabIndex={-1} className="m-0"><Text size="md" weight="medium">{c.id} · {c.name}</Text></h3>
          <Text mono block className="overflow-x-auto whitespace-pre-wrap"><code>{c.formula}</code></Text>
          <Text as="p" size="xs" tone="muted">Golden vectors: {c.golden_vectors.length ? c.golden_vectors.join(', ') : 'none'}</Text>
        </article>)}
        {calcs.data && !items.length && <Text tone="muted">No calculations match “{query}”</Text>}
      </div>
    </Panel>}
  </div>;
}
