import { useState } from 'react';
import Decimal from 'decimal.js';
import { TriangleAlert } from 'lucide-react';
import { LineageButton } from '../../components/LineageDrawer';
import { EmptyState, ErrorState, StatusBadge } from '../../components/ui';
import { formatMoney } from '../../components/ui/Money';
import { profitPath, useApiGet, type MoneyValue } from '../../profitApi';
import { PERIODS, useReportFilter } from '../../shell/filters';
import { Flags } from './format';
import { MoneyText } from '../../components/atoms/Money';
import { percent } from '../../utils/format';

/* SCR-121 Channel & entity mix, consolidation and intercompany elimination (F-M07, REQ-112,
   REQ-181; CALC-101, CALC-100, CALC-110, CALC-026 / CALC-081). Every amount, share and the
   elimination sign come from /api/v1/profit/mix; this screen sums and converts nothing. */

interface Pair { entity: MoneyValue | null; reporting: MoneyValue | null }
interface MixRow {
  kind: 'entity' | 'elimination' | 'consolidated'; entity_id: string | null; entity_name: string;
  entity_currency: string | null; cells: Record<string, Pair | undefined>; shares: Record<string, string | null>;
}
interface Mix {
  currency: string; from: string; to: string; basis: 'compat' | 'cm'; fx: 'ledger' | 'period_end';
  channels: string[]; rows: MixRow[];
  fx_rates: { id: number | string; base: string; quote: string; rate: string; date: string; source: string }[];
  eliminations: { invoice_id: string; invoice_ref: string; day: string; seller_entity: string; buyer_entity: string; amount: MoneyValue | null }[];
  unrealised: { status: 'unknown' | 'computed'; ic_sales: MoneyValue | null; ic_cost: MoneyValue | null;
    unsold_share: string | null; amount: MoneyValue | null; detail: string };
  unmatched: { invoice_id: string; invoice_ref: string; seller_entity: string; buyer_entity: string; amount: MoneyValue | null }[];
  flags: string[]; status: 'complete' | 'incomplete';
}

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

/** Screen-reader text for a signed server amount: "minus ₹40,000.00". */
function spoken(v: MoneyValue | null | undefined): string {
  if (!v) return 'unavailable';
  const text = formatMoney(v.amount, v.currency) ?? 'unavailable';
  return text.startsWith('-') ? `minus ${text.slice(1)}` : text;
}
const shareText = (r: MixRow, channels: string[]) =>
  channels.map(ch => `${label(ch)} ${percent(r.shares[ch])}`).join(', ');

function ShareBar({ row, channels }: { row: MixRow; channels: string[] }) {
  // Presentation only: segment widths from the server ratio strings (CALC-101).
  return <span className="share-bar" aria-hidden="true">{channels.map((ch, i) => {
    const s = row.shares[ch];
    if (s == null) return null;
    return <span key={ch} className={`share-seg share-seg-${i % 5}`}
      style={{ width: `${new Decimal(s).times(100).toDecimalPlaces(1).toNumber()}%` }} />;
  })}</span>;
}

function CellValue({ row, pair, currency }: { row: MixRow; pair: Pair | undefined; currency: string }) {
  if (row.kind !== 'entity') return <MoneyText value={pair?.reporting} />;
  return <>
    <MoneyText value={pair?.entity} />
    {row.entity_currency !== currency && <span className="tiny block">{currency} <MoneyText value={pair?.reporting} /></span>}
  </>;
}

export function Mix({ workspace, preview, onSessionExpired, onOpenCell, onOpenInvoice }: {
  workspace: string; preview: boolean; onSessionExpired: () => void;
  onOpenCell: (entity: string, channel: string) => void; onOpenInvoice: (invoiceId: string) => void;
}) {
  const { filter } = useReportFilter();
  const [fx, setFx] = useState<'ledger' | 'period_end'>('ledger');
  const [basis, setBasis] = useState<'compat' | 'cm'>('compat');
  const [pane, setPane] = useState<'matrix' | 'side'>('matrix');
  const mix = useApiGet<Mix>(!preview && workspace ? profitPath('mix', filter, { basis, fx }) : null, workspace, onSessionExpired);

  if (preview) return <section className="panel"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load the channel and entity mix." /></section>;

  const d = mix.data;
  const cols = d ? [...d.channels, 'total'] : [];
  const periodLabel = PERIODS.find(([k]) => k === filter.period)?.[1] ?? filter.period;
  const toggle = <T extends string,>(legend: string, value: T, set: (v: T) => void, options: [T, string][]) =>
    <div className="table-tabs" role="group" aria-label={legend}>{options.map(([v, text]) =>
      <button key={v} type="button" aria-pressed={value === v} onClick={() => set(v)}>{text}</button>)}</div>;

  return <>
    {mix.error && <ErrorState message={mix.error} retry={mix.retry} />}
    <div className="table-toolbar mix-toolbar">
      {toggle('FX presentation', fx, setFx, [['ledger', 'Ledger rates'], ['period_end', 'Period-end rate (compat)']])}
      {toggle('Sales basis', basis, setBasis, [['compat', 'Compat sales'], ['cm', 'Net sales']])}
      <span className="mix-pane-switch">{toggle('Section', pane, setPane, [['matrix', 'Matrix'], ['side', 'FX & eliminations']])}</span>
    </div>
    {d && <p className="scope-line">{d.from} to {d.to} · {periodLabel} · {d.currency} ·{' '}
      {d.fx === 'ledger' ? 'Ledger FX (line-wise rates)' : 'Period-end rate (presentation only)'}{' '}
      <StatusBadge tone={d.status === 'complete' ? 'success' : 'warning'} label={d.status === 'complete' ? 'Complete' : 'Incomplete'} />
      {' '}<Flags flags={d.flags} /></p>}
    {d?.flags.includes('FX_MISSING') && <div className="alert-banner" role="alert">
      <TriangleAlert size={18} aria-hidden="true" /><span>An FX rate for this period is missing — consolidated totals
        withheld. They show “—” until the rate is entered, never a stale-rate estimate.</span></div>}
    {mix.loading && !d && <p role="status" className="panel loading-panel">Loading channel mix…</p>}

    {d && <div className="mix-layout" data-pane={pane}>
      <div className="mix-main">
        <section className="panel data-table mix-matrix" aria-label="Channel and entity matrix">
          <div className="table-toolbar"><h2 className="panel-title">Channel &amp; entity matrix</h2></div>
          <div className="table-scroll"><table>
            <caption className="sr-only">Sales by entity and channel, {d.basis === 'cm' ? 'net sales' : 'compat sales'}, reporting currency {d.currency}</caption>
            <thead><tr><th scope="col">Entity</th>
              {cols.map(ch => <th key={ch} scope="col" className="numeric">{label(ch)}</th>)}
              <th scope="col">Share %</th></tr></thead>
            <tbody>{d.rows.map((row, ri) => <tr key={`${row.kind}-${row.entity_id ?? ri}`}
              className={row.kind === 'elimination' ? 'elimination-row' : row.kind === 'consolidated' ? 'total-row' : undefined}>
              <th scope="row"><span className="row-title">{rowName(row)}</span>
                {row.kind === 'elimination' && <span className="ic-tag">IC</span>}
                {row.kind === 'entity' && row.entity_currency && <span className="tiny block">{row.entity_currency}</span>}</th>
              {cols.map(ch => {
                const pair = row.cells[ch];
                if (row.kind === 'elimination') return <td key={ch} className="numeric"
                  aria-label={`Intercompany elimination, ${ch === 'total' ? '' : `${label(ch)}, `}${spoken(pair?.reporting)}`}>
                  <MoneyText value={pair?.reporting} /></td>;
                const entity = row.kind === 'consolidated' ? 'consolidated' : row.entity_id ?? 'consolidated';
                return <td key={ch} className="numeric">
                  <button type="button" className="text-button mix-cell" onClick={() => onOpenCell(entity, FILTER_CHANNEL[ch] ?? '')}>
                    <CellValue row={row} pair={pair} currency={d.currency} />
                    <span className="sr-only">, open {rowName(row)} · {label(ch)} in Business overview</span></button>
                  {row.kind === 'consolidated' && ch === 'total' && <LineageButton metric="sales" label="Consolidated sales" basis={d.basis} />}
                </td>;
              })}
              <td>{row.kind !== 'elimination' && <><ShareBar row={row} channels={d.channels} />
                <span className="sr-only">{shareText(row, d.channels)}</span></>}</td>
            </tr>)}
              {!d.rows.length && <tr><td colSpan={cols.length + 2}><EmptyState title="No entities in this view"
                detail="Your access or the entity filter leaves nothing to consolidate." /></td></tr>}
            </tbody></table></div>
        </section>

        <ul className="mix-cards" aria-label="Entities">{d.rows.map((row, ri) => <li key={`${row.kind}-${row.entity_id ?? ri}`}
          className={`panel mix-card${row.kind === 'elimination' ? ' elimination-row' : ''}`}>
          <h3>{rowName(row)}{row.kind === 'elimination' && <span className="ic-tag">IC</span>}</h3>
          <p aria-label={row.kind === 'elimination' ? `Intercompany elimination, ${spoken(row.cells.total?.reporting)}` : undefined}>
            <CellValue row={row} pair={row.cells.total} currency={d.currency} /></p>
          {row.kind !== 'elimination' && <p className="tiny">{shareText(row, d.channels)}</p>}
        </li>)}</ul>

        <section className="panel data-table" aria-label="Channel share by entity">
          <div className="table-toolbar"><h2 className="panel-title">Channel share by entity</h2></div>
          <div className="table-scroll"><table>
            <caption className="sr-only">Channel share of each entity's sales, percent</caption>
            <thead><tr><th scope="col">Entity</th>{d.channels.map(ch => <th key={ch} scope="col" className="numeric">{label(ch)}</th>)}</tr></thead>
            <tbody>{d.rows.filter(r => r.kind !== 'elimination').map((row, ri) => <tr key={`${row.kind}-${row.entity_id ?? ri}`}>
              <th scope="row">{rowName(row)}</th>
              {d.channels.map(ch => <td key={ch} className="numeric">{percent(row.shares[ch])}</td>)}</tr>)}</tbody></table></div>
        </section>
      </div>

      <aside className="mix-side" aria-label="Consolidation details">
        <section className="panel data-table" aria-label="FX rates used">
          <div className="table-toolbar"><h2 className="panel-title">FX rates used</h2></div>
          {d.fx_rates.length ? <div className="table-scroll"><table><caption className="sr-only">FX rates used</caption>
            <thead><tr><th scope="col">Pair</th><th scope="col" className="numeric">Rate</th><th scope="col">Date</th><th scope="col">Source</th></tr></thead>
            <tbody>{d.fx_rates.map(r => <tr key={r.id}><th scope="row">{r.base}/{r.quote}</th>
              <td className="numeric">{r.rate}</td><td>{r.date}</td><td>{r.source}</td></tr>)}</tbody></table></div>
            : <p className="tiny mix-note">None (single currency).</p>}
        </section>

        <section className="panel" aria-label="Elimination entries">
          <div className="table-toolbar"><h2 className="panel-title">Elimination entries</h2></div>
          {d.eliminations.length ? <ul className="mix-list">{d.eliminations.map(e => <li key={e.invoice_id}>
            <button type="button" className="text-button" onClick={() => onOpenInvoice(e.invoice_id)}>
              {e.invoice_ref}<span className="sr-only"> — open invoice</span></button>
            <span className="tiny block">{e.day} · {e.seller_entity} → {e.buyer_entity}</span>
            <MoneyText value={e.amount} /></li>)}</ul>
            : <p className="tiny mix-note">No intercompany sales in this period.</p>}
        </section>

        <section className="panel" aria-label="Unrealised profit in closing stock">
          <div className="table-toolbar"><h2 className="panel-title">Unrealised profit in the buyer's closing stock</h2></div>
          {d.unrealised.status === 'computed' ? <dl className="lineage-dl mix-note">
            <dt>Intercompany sales</dt><dd><MoneyText value={d.unrealised.ic_sales} /></dd>
            <dt>Seller cost</dt><dd><MoneyText value={d.unrealised.ic_cost} /></dd>
            <dt>Unsold share</dt><dd>{percent(d.unrealised.unsold_share)}</dd>
            <dt>Removed from consolidated gross profit</dt><dd><MoneyText value={d.unrealised.amount} /></dd></dl>
            : <p className="mix-note"><StatusBadge tone="warning" label="Not yet computed" /> {d.unrealised.detail}</p>}
        </section>

        <section className="panel" aria-label="Unmatched intercompany items">
          <div className="table-toolbar"><h2 className="panel-title">Unmatched intercompany items</h2></div>
          {d.unmatched.length ? <ul className="mix-list">{d.unmatched.map(u => <li key={u.invoice_id}>
            <span className="warning-text"><TriangleAlert size={15} aria-hidden="true" /> Unmatched: {u.invoice_ref}</span>
            <span className="tiny block">{u.seller_entity} → {u.buyer_entity} · no matching buyer purchase record</span>
            <MoneyText value={u.amount} /></li>)}</ul>
            : <p className="tiny mix-note">Every intercompany sale has a matching purchase.</p>}
        </section>
      </aside>
    </div>}
  </>;
}
