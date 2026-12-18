import { useState } from 'react';
import Decimal from 'decimal.js';
import { TriangleAlert } from 'lucide-react';
import { Badge, Button, formatMoney, MoneyText, Text } from '../../../components/atoms';
import { Flags, Notice, Panel } from '../../../components/molecules';
import { ShareBar } from '../../../components/molecules/ShareBar';
import { ToggleGroup } from '../../../components/molecules/ToggleGroup';
import { DataTable, LineageButton } from '../../../components/organisms';
import { ReportTable, type ReportColumn } from '../../../components/organisms/ReportTable';
import { EmptyState, ErrorState } from '../../../components/templates';
import { profitPath, type MoneyValue } from '../../../services/profit';
import { useApiGet } from '../../../hooks/useApiGet';
import { PERIODS } from '../../../utils/reportFilter';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { percent } from '../../../utils/format';
import type { FxMode, Mix as MixBody, MixPane, MixProps, MixRow, Pair, SalesBasis } from './Mix.Types';

/* SCR-121 Channel & entity mix, consolidation and intercompany elimination (F-M07, REQ-112,
   REQ-181; CALC-101, CALC-100, CALC-110, CALC-026 / CALC-081). Every amount, share and the
   elimination sign come from /api/v1/profit/mix; this screen sums and converts nothing. */

const CHANNEL_LABELS: Record<string, string> = {
  amazon: 'Amazon', shopify: 'Shopify', b2b_external: 'B2B external', b2b_intercompany: 'B2B intercompany',
  other: 'Other', total: 'Total',
};
// Mix channel -> report-filter channel (rule 13); '' = all channels of the entity.
const FILTER_CHANNEL: Record<string, string> = {
  amazon: 'amazon', shopify: 'shopify', b2b_external: 'b2b', b2b_intercompany: 'b2b',
};
const label = (ch: string) => CHANNEL_LABELS[ch] ?? ch;
const rowName = (r: MixRow) => (r.kind === 'elimination' ? 'Intercompany elimination'
  : r.kind === 'consolidated' ? 'Consolidated' : r.entity_name);
const rowKey = (r: MixRow) => `${r.kind}-${r.entity_id ?? ''}`;

/** Screen-reader text for a signed server amount: "minus ₹40,000.00". */
function spoken(v: MoneyValue | null | undefined): string {
  if (!v) return 'unavailable';
  const text = formatMoney(v.amount, v.currency) ?? 'unavailable';
  return text.startsWith('-') ? `minus ${text.slice(1)}` : text;
}
const shareText = (r: MixRow, channels: string[]) =>
  channels.map(ch => `${label(ch)} ${percent(r.shares[ch])}`).join(', ');
// Presentation only: segment widths from the server ratio strings (CALC-101).
const segments = (r: MixRow, channels: string[]) => channels.flatMap((ch, i) => {
  const s = r.shares[ch];
  return s == null ? [] : [{ key: ch, color: ((i % 5) + 1) as 1 | 2 | 3 | 4 | 5,
    percent: new Decimal(s).times(100).toDecimalPlaces(1).toNumber() }];
});

function CellValue({ row, pair, currency }: { row: MixRow; pair: Pair | undefined; currency: string }) {
  if (row.kind !== 'entity') return <MoneyText value={pair?.reporting} />;
  return <>
    <MoneyText value={pair?.entity} />
    {row.entity_currency !== currency && <Text block size="xs">{currency} <MoneyText value={pair?.reporting} /></Text>}
  </>;
}

export function Mix({ workspace, preview, onSessionExpired, onOpenCell, onOpenInvoice }: MixProps) {
  const { filter } = useReportFilter();
  const [fx, setFx] = useState<FxMode>('ledger');
  const [basis, setBasis] = useState<SalesBasis>('compat');
  const [pane, setPane] = useState<MixPane>('matrix');
  const mix = useApiGet<MixBody>(!preview && workspace ? profitPath('mix', filter, { basis, fx }) : null, workspace, onSessionExpired);

  if (preview) return <Panel title="Channel and entity matrix"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load the channel and entity mix" /></Panel>;

  const d = mix.data;
  const periodLabel = PERIODS.find(([k]) => k === filter.period)?.[1] ?? filter.period;
  const matrix: ReportColumn<MixRow>[] = d ? [
    { key: 'entity', header: 'Entity', rowHeader: true, cell: row => <>{rowName(row)}
      {row.kind === 'elimination' && <Text size="xs" tone="muted" className="ml-2">IC</Text>}
      {row.kind === 'entity' && row.entity_currency && <Text block size="xs">{row.entity_currency}</Text>}</> },
    ...[...d.channels, 'total'].map((ch): ReportColumn<MixRow> => ({ key: ch, header: label(ch), align: 'right', cell: row => {
      const pair = row.cells[ch];
      if (row.kind === 'elimination') return <span
        aria-label={`Intercompany elimination, ${ch === 'total' ? '' : `${label(ch)}, `}${spoken(pair?.reporting)}`}>
        <MoneyText value={pair?.reporting} /></span>;
      const entity = row.kind === 'consolidated' ? 'consolidated' : row.entity_id ?? 'consolidated';
      return <span className="inline-flex items-center justify-end gap-1">
        <Button variant="ghost" onClick={() => onOpenCell(entity, FILTER_CHANNEL[ch] ?? '')}>
          <span><CellValue row={row} pair={pair} currency={d.currency} /></span>
          <span className="sr-only">, open {rowName(row)} · {label(ch)} in Business overview</span></Button>
        {row.kind === 'consolidated' && ch === 'total' && <LineageButton metric="sales" label="Consolidated sales" basis={d.basis} />}
      </span>;
    } })),
    { key: 'share', header: 'Share %', cell: row => row.kind !== 'elimination' && <>
      <ShareBar segments={segments(row, d.channels)} /><span className="sr-only">{shareText(row, d.channels)}</span></> },
  ] : [];

  return <div className="flex flex-col gap-4">
    {mix.error && <ErrorState message={mix.error} retry={mix.retry} />}
    {/* a visible name over each toggle group: "Ledger rates" or "Compat sales" alone does not say what it switches */}
    <div className="flex flex-wrap items-end gap-x-6 gap-y-3">
      <div className="flex flex-col gap-1"><Text weight="medium">FX presentation</Text>
        <ToggleGroup label="FX presentation" value={fx} onChange={setFx} options={[['ledger', 'Ledger rates'], ['period_end', 'Period-end rate (compat)']]} /></div>
      <div className="flex flex-col gap-1"><Text weight="medium">Sales basis</Text>
        <ToggleGroup label="Sales basis" value={basis} onChange={setBasis} options={[['compat', 'Compat sales'], ['cm', 'Net sales']]} /></div>
      <div className="flex flex-col gap-1 lg:hidden"><Text weight="medium">Section</Text>
        <ToggleGroup label="Section" value={pane} onChange={setPane} options={[['matrix', 'Matrix'], ['side', 'FX & eliminations']]} /></div>
    </div>
    {d && <Text as="p" tone="muted">{d.from} to {d.to} · {periodLabel} · {d.currency} ·{' '}
      {d.fx === 'ledger' ? 'Ledger FX (line-wise rates)' : 'Period-end rate (presentation only)'}{' '}
      <Badge tone={d.status === 'complete' ? 'success' : 'warning'} label={d.status === 'complete' ? 'Complete' : 'Incomplete'} />
      {' '}<Flags flags={d.flags} /></Text>}
    {d?.flags.includes('FX_MISSING') && <Notice tone="danger">An FX rate for this period is missing — consolidated totals
      withheld. They show “—” until the rate is entered, never a stale-rate estimate.</Notice>}
    {mix.loading && !d && <div role="status"><Text tone="muted">Loading channel mix…</Text></div>}

    {d && <div className="grid items-start gap-4 lg:grid-cols-3">
      <div className={pane === 'matrix' ? 'flex min-w-0 flex-col gap-4 lg:col-span-2' : 'hidden min-w-0 flex-col gap-4 lg:col-span-2 lg:flex'}>
        <div className="hidden sm:block">
          <Panel title="Channel and entity matrix" flush>
            <ReportTable caption={`Sales by entity and channel, ${d.basis === 'cm' ? 'net sales' : 'compat sales'}, reporting currency ${d.currency}`}
              columns={matrix} rows={d.rows} rowKey={rowKey}
              rowTone={r => (r.kind === 'consolidated' ? 'total' : r.kind === 'elimination' ? 'muted' : undefined)}
              empty={{ title: 'No entities in this view', detail: 'Your access or the entity filter leaves nothing to consolidate' }} />
          </Panel>
        </div>

        <ul aria-label="Entities" className="m-0 grid list-none gap-3 p-0 sm:hidden">{d.rows.map(row => <li key={rowKey(row)}>
          <Panel title={rowName(row)} description={row.kind === 'elimination' ? 'Intercompany (IC)' : undefined}>
            <p aria-label={row.kind === 'elimination' ? `Intercompany elimination, ${spoken(row.cells.total?.reporting)}` : undefined}>
              <CellValue row={row} pair={row.cells.total} currency={d.currency} /></p>
            {row.kind !== 'elimination' && <Text as="p" size="xs" tone="muted">{shareText(row, d.channels)}</Text>}
          </Panel></li>)}</ul>

        <Panel title="Channel share by entity" flush>
          <DataTable caption="Channel share of each entity's sales, percent" rows={d.rows.filter(r => r.kind !== 'elimination')} rowKey={rowKey}
            columns={[{ key: 'entity', header: 'Entity', rowHeader: true, cell: row => rowName(row) },
              ...d.channels.map(ch => ({ key: ch, header: label(ch), align: 'right' as const, cell: (row: MixRow) => percent(row.shares[ch]) }))]} />
        </Panel>
      </div>

      <aside aria-label="Consolidation details" className={pane === 'side' ? 'flex min-w-0 flex-col gap-4' : 'hidden min-w-0 flex-col gap-4 lg:flex'}>
        <Panel title="FX rates used" flush={d.fx_rates.length > 0}>
          {d.fx_rates.length ? <DataTable caption="FX rates used" rows={d.fx_rates} rowKey={r => String(r.id)} columns={[
            { key: 'pair', header: 'Pair', rowHeader: true, cell: r => `${r.base}/${r.quote}` },
            { key: 'rate', header: 'Rate', align: 'right', cell: r => r.rate },
            { key: 'date', header: 'Date', cell: r => r.date },
            { key: 'source', header: 'Source', cell: r => r.source }]} />
            : <Text size="xs" tone="muted">None (single currency)</Text>}
        </Panel>

        <Panel title="Elimination entries">
          {d.eliminations.length ? <ul className="m-0 flex list-none flex-col gap-3 p-0">{d.eliminations.map(e => <li key={e.invoice_id}>
            <Button variant="ghost" onClick={() => onOpenInvoice(e.invoice_id)}>
              {e.invoice_ref}<span className="sr-only"> — open invoice</span></Button>
            <Text block size="xs" tone="muted">{e.day} · {e.seller_entity} → {e.buyer_entity}</Text>
            <MoneyText value={e.amount} /></li>)}</ul>
            : <Text size="xs" tone="muted">No intercompany sales in this period</Text>}
        </Panel>

        <Panel title="Unrealised profit in closing stock" description="Held in the buyer's closing stock">
          {d.unrealised.status === 'computed' ? <dl className="m-0 grid grid-cols-2 gap-2">
            <dt><Text tone="muted">Intercompany sales</Text></dt><dd className="m-0 text-right"><MoneyText value={d.unrealised.ic_sales} /></dd>
            <dt><Text tone="muted">Seller cost</Text></dt><dd className="m-0 text-right"><MoneyText value={d.unrealised.ic_cost} /></dd>
            <dt><Text tone="muted">Unsold share</Text></dt><dd className="m-0 text-right">{percent(d.unrealised.unsold_share)}</dd>
            <dt><Text tone="muted">Removed from consolidated gross profit</Text></dt><dd className="m-0 text-right"><MoneyText value={d.unrealised.amount} /></dd></dl>
            : <p className="m-0 flex flex-wrap items-center gap-2"><Badge tone="warning" label="Not yet computed" /><Text>{d.unrealised.detail}</Text></p>}
        </Panel>

        <Panel title="Unmatched intercompany items">
          {d.unmatched.length ? <ul className="m-0 flex list-none flex-col gap-3 p-0">{d.unmatched.map(u => <li key={u.invoice_id}>
            <Text tone="warning" className="inline-flex items-center gap-1"><TriangleAlert size={16} aria-hidden="true" />Unmatched: {u.invoice_ref}</Text>
            <Text block size="xs" tone="muted">{u.seller_entity} → {u.buyer_entity} · no matching buyer purchase record</Text>
            <MoneyText value={u.amount} /></li>)}</ul>
            : <Text size="xs" tone="muted">Every intercompany sale has a matching purchase</Text>}
        </Panel>
      </aside>
    </div>}
  </div>;
}
