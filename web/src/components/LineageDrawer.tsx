import { createContext, useContext, useEffect, useId, useRef, useState } from 'react';
import { ChevronRight, Copy, Info, X } from 'lucide-react';
import { Flags } from './molecules/Flags';
import { MoneyText } from './atoms/Money';
import { multiple, percent } from '../utils/format';
import { profitPath, type MoneyValue } from '../services/profit';
import { useApiGet } from '../hooks/useApiGet';
import type { ScreenId } from '../routes';
import { useReportFilter } from '../hooks/useReportFilter';
import { type ReportFilter } from '../utils/reportFilter';
import { formatMoney } from './ui/Money';
import { StatusBadge } from './ui/StatusBadge';
import { When } from './ui/When';

/* SCR-129 calculation lineage drawer (F-B14, REQ-081): GET /api/v1/explain/{metric} with the
   invoking number's filters. Presentation only — every value comes from the server; null is "—". */

type Basis = 'compat' | 'cm';
export interface LineageInput {
  metric: string; label: string; value: MoneyValue | null; calc_id: string | null; flags: string[]; estimated: boolean;
}
export interface Explain {
  metric: string; label: string; basis: Basis; kind: 'money' | 'ratio' | 'count'; value: MoneyValue | null;
  ratio: string | null; count: number | null; currency: string; from: string; to: string;
  calc: { id: string; name: string; formula: string; golden_vectors: string[] } | null; note: string;
  inputs: LineageInput[]; flags: string[]; status: string;
  reconciliation: { np_compat: MoneyValue | null; np_cm: MoneyValue | null; equal: boolean | null };
  sources: {
    orders: number; order_lines: number; refunds: number; fee_events: number; ad_spend_days: number; b2b_lines: number;
    sample: { kind: string; ref: string; day: string }[];
  };
  fx_rate_ids: number[]; data_as_of: string | null;
}

/** Session context the Shell provides so a LineageButton needs only {metric, label, basis}. */
export interface LineageSession {
  workspace: string; preview: boolean; onSessionExpired: () => void; go?: (screen: ScreenId) => void;
}
export const LineageContext = createContext<LineageSession>({
  workspace: '', preview: true, onSessionExpired: () => undefined,
});

const MAX_LEVELS = 3;
const MULTIPLES = new Set(['roas', 'poas', 'mer']);
const SOURCE_LABELS: [keyof Omit<Explain['sources'], 'sample'>, string][] = [
  ['orders', 'Orders'], ['order_lines', 'Order lines'], ['refunds', 'Refunds'], ['fee_events', 'Fee events'],
  ['ad_spend_days', 'Ad spend days'], ['b2b_lines', 'B2B lines'],
];
const VIEWER_TZ = Intl.DateTimeFormat().resolvedOptions().timeZone;

const moneyText = (v: MoneyValue | null) => (v ? formatMoney(v.amount, v.currency) ?? '—' : '—');
function valueText(x: Explain): string {
  if (x.kind === 'money') return moneyText(x.value);
  if (x.kind === 'count') return x.count === null ? '—' : String(x.count);
  return MULTIPLES.has(x.metric) ? multiple(x.ratio) : percent(x.ratio);
}

/** Plain-text summary for "Copy explanation". */
export function explanationText(x: Explain): string {
  return [
    `${x.label}: ${valueText(x)} (${x.from} to ${x.to}, ${x.basis === 'cm' ? 'contribution view' : 'compat mode'})`,
    x.calc ? `${x.calc.id} ${x.calc.name}: ${x.calc.formula}` : 'No calculation contract',
    ...x.inputs.map(i => `- ${i.label}: ${moneyText(i.value)}${i.estimated ? ' (estimated)' : ''}${i.flags.length ? ` [${i.flags.join(', ')}]` : ''}`),
    x.reconciliation.equal === null ? '' : `Reconciliation: compat ${moneyText(x.reconciliation.np_compat)} vs contribution ${moneyText(x.reconciliation.np_cm)} — ${x.reconciliation.equal ? 'equal' : 'differ'}`,
    x.note,
  ].filter(Boolean).join('\n');
}

interface Level { metric: string; label: string }

function explainPath(metric: string, filter: ReportFilter, basis: Basis) {
  return `/explain/${encodeURIComponent(metric)}?${profitPath('', filter, { basis }).split('?')[1]}`;
}

export function LineageDrawer({ metric, label, basis = 'compat', filter, onClose }: {
  metric: string; label: string; basis?: Basis; filter: ReportFilter; onClose: () => void;
}) {
  const session = useContext(LineageContext);
  const ref = useRef<HTMLDialogElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const titleId = useId();
  const [stack, setStack] = useState<Level[]>([{ metric, label }]);
  const [copied, setCopied] = useState('');
  const top = stack[stack.length - 1];
  const explain = useApiGet<Explain>(explainPath(top.metric, filter, basis), session.workspace, session.onSessionExpired);
  const x = explain.loading ? undefined : explain.data;

  useEffect(() => {
    const node = ref.current;
    if (!node || node.open) return;
    // jsdom lacks showModal; the open attribute keeps the drawer testable.
    if (typeof node.showModal === 'function') node.showModal(); else node.setAttribute('open', '');
  }, []);
  useEffect(() => { headingRef.current?.focus(); setCopied(''); }, [stack.length]);

  const back = () => (stack.length > 1 ? setStack(s => s.slice(0, -1)) : onClose());
  const diagnostics = () => { onClose(); session.go?.('SCR-114'); };

  async function copy() {
    if (!x) return;
    try {
      if (!navigator.clipboard?.writeText) throw new Error('unavailable');
      await navigator.clipboard.writeText(explanationText(x));
      setCopied('Explanation copied');
    } catch { setCopied('Copy unavailable in this browser'); }
  }

  return <dialog ref={ref} className="lineage-dialog lineage-drawer" aria-labelledby={titleId}
    onCancel={e => { e.preventDefault(); back(); }}
    onKeyDown={e => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); back(); } }}>
    <div className="drawer-header">
      {stack.length > 1 ? <nav aria-label="Lineage levels" className="lineage-crumbs"><ol>
        {stack.map((level, i) => <li key={`${level.metric}-${i}`}>
          {i < stack.length - 1
            ? <button type="button" className="text-button" onClick={() => setStack(s => s.slice(0, i + 1))}>{level.label}</button>
            : <span aria-current="location">{level.label}</span>}
          {i < stack.length - 1 && <ChevronRight size={13} aria-hidden="true" />}</li>)}</ol></nav>
        : <span className="tiny muted">How is this calculated?</span>}
      <button type="button" className="icon-button" onClick={onClose} aria-label={`Close ${top.label} lineage`}><X size={18} /></button>
    </div>
    <h2 id={titleId} ref={headingRef} tabIndex={-1}>{x?.label ?? top.label}</h2>
    {explain.error && <p role="alert" className="tiny">Lineage unavailable: {explain.error}</p>}
    {!x && !explain.error && <p role="status" className="tiny">Loading lineage…</p>}
    {x && <div className="lineage-body">
      <p className="lineage-value"><strong>{x.kind === 'money' ? <MoneyText value={x.value} /> : valueText(x)}</strong></p>
      <p className="tiny">{x.from} to {x.to} · {x.basis === 'cm' ? 'Contribution view' : 'Compat mode'} · {x.currency}
        {' '}<StatusBadge tone={x.status === 'fresh' ? 'success' : 'warning'} label={x.status === 'fresh' ? 'Complete' : 'Incomplete'} />
        {' '}<Flags flags={x.flags} /></p>

      <section aria-labelledby={`${titleId}-def`}><h3 id={`${titleId}-def`}>Definition</h3>
        {x.calc ? <>
          <p><strong>{x.calc.id}</strong> · {x.calc.name}</p>
          <p><span className="sr-only">Formula: </span><code>{x.calc.formula}</code></p>
          {x.calc.golden_vectors.length > 0 && <p className="tiny">Golden vectors: {x.calc.golden_vectors.join(', ')}</p>}
        </> : <p className="tiny">No calculation contract: this figure is read directly from source records.</p>}
        {x.note && <p className="tiny">{x.note}</p>}
      </section>

      {x.inputs.length > 0 && <section aria-labelledby={`${titleId}-in`}><h3 id={`${titleId}-in`}>Inputs</h3>
        <ul className="lineage-inputs">{x.inputs.map(input => <li key={input.metric}>
          <span className="lineage-input-label">{input.label}{input.calc_id && <span className="tiny muted"> · {input.calc_id}</span>}</span>
          <MoneyText value={input.value} />
          {input.estimated && <><StatusBadge tone="warning" label="est." /><span className="tiny">Estimated</span></>}
          <Flags flags={input.flags} />
          {stack.length < MAX_LEVELS
            ? <button type="button" className="icon-button lineage-button" aria-label={`How is ${input.label} calculated?`}
              onClick={() => setStack(s => [...s, { metric: input.metric, label: input.label }])}><Info size={16} aria-hidden="true" /></button>
            : <button type="button" className="text-button" onClick={diagnostics}>Open in diagnostics</button>}
        </li>)}</ul></section>}

      {x.reconciliation.equal !== null && <section aria-labelledby={`${titleId}-rec`}><h3 id={`${titleId}-rec`}>Reconciliation</h3>
        <dl className="lineage-dl"><dt>Compat net profit</dt><dd><MoneyText value={x.reconciliation.np_compat} /></dd>
          <dt>Contribution net profit</dt><dd><MoneyText value={x.reconciliation.np_cm} /></dd></dl>
        {x.reconciliation.equal
          ? <StatusBadge tone="success" label="Both views equal ✓" />
          : <StatusBadge tone="danger" label="Views differ" />}
      </section>}

      <section aria-labelledby={`${titleId}-src`}><h3 id={`${titleId}-src`}>Source rows</h3>
        <dl className="lineage-dl">{SOURCE_LABELS.map(([key, text]) => <div key={key} className="lineage-dl-row">
          <dt>{text}</dt><dd>{x.sources[key]}</dd></div>)}</dl>
        {x.sources.sample.length > 0 && <ul className="lineage-sample tiny">{x.sources.sample.slice(0, 20).map((s, i) =>
          <li key={`${s.kind}-${s.ref}-${i}`}>{s.day} · {s.kind} · <code>{s.ref}</code></li>)}</ul>}
        <p className="tiny">FX rates used: {x.fx_rate_ids.length ? x.fx_rate_ids.length : 'none'} · Data as of{' '}
          {x.data_as_of ? <When value={x.data_as_of} tz={VIEWER_TZ} /> : 'no source records'}</p>
      </section>

      <div className="inline-actions">
        <button type="button" className="secondary-button" onClick={() => void copy()}><Copy size={15} aria-hidden="true" />Copy explanation</button>
        <span role="status" className="tiny">{copied}</span>
      </div>
    </div>}
  </dialog>;
}

/** "ⓘ How is this calculated?" — opens SCR-129 with the current report filters. */
export function LineageButton({ metric, label, basis, period }: {
  metric: string; label: string; basis?: Basis; period?: string;
}) {
  const session = useContext(LineageContext);
  const { filter } = useReportFilter();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLButtonElement>(null);
  const opened = useRef(false);
  // Focus returns to the invoking button once the modal drawer has left the DOM.
  useEffect(() => { if (open) opened.current = true; else if (opened.current) ref.current?.focus(); }, [open]);
  if (session.preview || !session.workspace) return null;
  const close = () => setOpen(false);
  return <>
    <button ref={ref} type="button" className="icon-button lineage-button" aria-label={`How is ${label} calculated?`}
      onClick={() => setOpen(true)}><Info size={15} aria-hidden="true" /></button>
    {open && <LineageDrawer metric={metric} label={label} basis={basis}
      filter={period ? { ...filter, period, from: '', to: '' } : filter} onClose={close} />}
  </>;
}
