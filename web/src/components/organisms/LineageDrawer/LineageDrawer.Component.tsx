/* Layer: organisms > LineageDrawer. Purpose: SCR-129 calculation lineage drawer (F-B14, REQ-081):
   GET /api/v1/explain/{metric} with the invoking number's filters. Presentation only: every value
   comes from the server; null is "—". */
import { createContext, useContext, useEffect, useId, useRef, useState } from 'react';
import { ChevronRight, Copy, Info, X } from 'lucide-react';
import { Badge } from '../../atoms/Badge';
import { Button } from '../../atoms/Button';
import { IconButton } from '../../atoms/IconButton';
import { formatMoney, MoneyText } from '../../atoms/Money';
import { When } from '../../atoms/When';
import { Flags } from '../../molecules/Flags';
import { useApiGet } from '../../../hooks/useApiGet';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { multiple, percent } from '../../../utils/format';
import { reportQuery, type ReportFilter } from '../../../utils/reportFilter';
import type { MoneyValue } from '../../../services/profit';
import type { Basis, Explain, LineageButtonProps, LineageDrawerProps, LineageInput, LineageSession } from './LineageDrawer.Types';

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
const SMALL = 'm-0 text-xs text-muted';
const H3 = 'm-0 mb-2 text-md font-medium';
const DL = 'm-0 mb-2 grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 text-sm';
const DD = 'm-0 text-right tabular-nums';

const moneyText = (v: MoneyValue | null) => (v ? formatMoney(v.amount, v.currency) ?? '—' : '—');
const inputText = (i: LineageInput) => (i.count !== null && i.count !== undefined ? String(i.count) : moneyText(i.value));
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
    ...x.inputs.map(i => `- ${i.label}: ${inputText(i)}${i.estimated ? ' (estimated)' : ''}${i.flags.length ? ` [${i.flags.join(', ')}]` : ''}`),
    x.reconciliation.equal === null ? '' : `Reconciliation: compat ${moneyText(x.reconciliation.np_compat)} vs contribution ${moneyText(x.reconciliation.np_cm)} — ${x.reconciliation.equal ? 'equal' : 'differ'}`,
    x.note,
  ].filter(Boolean).join('\n');
}

interface Level { metric: string; label: string }

const explainPath = (metric: string, filter: ReportFilter, basis: Basis) =>
  `/explain/${encodeURIComponent(metric)}?${reportQuery(filter, { basis })}`;

export function LineageDrawer({ metric, label, basis = 'compat', filter, onClose }: LineageDrawerProps) {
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

  return <dialog ref={ref} aria-modal="true" aria-labelledby={titleId}
    className={'fixed inset-y-0 right-0 left-auto m-0 h-dvh max-h-dvh w-full max-w-110 overflow-y-auto border-0 border-l '
      + 'border-line bg-surface p-6 text-text shadow-high backdrop:bg-overlay'}
    onCancel={e => { e.preventDefault(); back(); }}
    onKeyDown={e => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); back(); } }}>
    <div className="mb-2 flex items-center justify-between gap-2">
      {stack.length > 1 ? <nav aria-label="Lineage levels"><ol className="m-0 flex list-none flex-wrap items-center gap-1 p-0 text-sm">
        {stack.map((level, i) => <li key={`${level.metric}-${i}`} className="inline-flex items-center gap-1">
          {i < stack.length - 1
            ? <Button variant="ghost" className="px-2" onClick={() => setStack(s => s.slice(0, i + 1))}>{level.label}</Button>
            : <span aria-current="location">{level.label}</span>}
          {i < stack.length - 1 && <ChevronRight size={16} className="text-muted" aria-hidden="true" />}</li>)}</ol></nav>
        : <span className="text-xs text-muted">How is this calculated?</span>}
      <IconButton onClick={onClose} label={`Close ${top.label} lineage`} icon={<X size={18} aria-hidden="true" />} />
    </div>
    <h2 id={titleId} ref={headingRef} tabIndex={-1} className="m-0 mb-3 text-lg font-medium focus:outline-none">{x?.label ?? top.label}</h2>
    {explain.error && <p role="alert" className="m-0 text-xs text-danger">Lineage unavailable: {explain.error}</p>}
    {!x && !explain.error && <p role="status" className={SMALL}>Loading lineage…</p>}
    {x && <div className="grid gap-4">
      <p data-lineage-value className="m-0 text-xl font-medium">{x.kind === 'money' ? <MoneyText value={x.value} /> : valueText(x)}</p>
      <p className={SMALL}>{x.from} to {x.to} · {x.basis === 'cm' ? 'Contribution view' : 'Compat mode'} · {x.currency}
        {' '}<Badge tone={x.status === 'fresh' ? 'success' : 'warning'} label={x.status === 'fresh' ? 'Complete' : 'Incomplete'} />
        {' '}<Flags flags={x.flags} /></p>

      <section aria-labelledby={`${titleId}-def`} className="flex flex-col gap-1 text-sm"><h3 id={`${titleId}-def`} className={H3}>Definition</h3>
        {x.calc ? <>
          <p className="m-0"><span className="font-medium">{x.calc.id}</span> · {x.calc.name}</p>
          <p className="m-0"><span className="sr-only">Formula: </span><code className="font-code wrap-anywhere">{x.calc.formula}</code></p>
          {x.calc.golden_vectors.length > 0 && <p className={SMALL}>Golden vectors: {x.calc.golden_vectors.join(', ')}</p>}
        </> : <p className={SMALL}>No calculation contract: this figure is read directly from source records.</p>}
        {x.note && <p className={SMALL}>{x.note}</p>}
      </section>

      {x.inputs.length > 0 && <section aria-labelledby={`${titleId}-in`}><h3 id={`${titleId}-in`} className={H3}>Inputs</h3>
        <ul className="m-0 grid list-none gap-1 p-0">{x.inputs.map(input => <li key={input.metric}
          className="flex flex-wrap items-center gap-2 border-b border-line text-sm">
          <span className="min-w-40 flex-1">{input.label}{input.calc_id && <span className="text-xs text-muted"> · {input.calc_id}</span>}</span>
          {input.count !== null && input.count !== undefined ? <span className="tabular-nums">{input.count}</span> : <MoneyText value={input.value} />}
          {input.estimated && <><Badge tone="warning" label="est." /><span className="text-xs text-muted">Estimated</span></>}
          <Flags flags={input.flags} />
          {stack.length < MAX_LEVELS
            ? <IconButton label={`How is ${input.label} calculated?`} icon={<Info size={16} aria-hidden="true" />}
              onClick={() => setStack(s => [...s, { metric: input.metric, label: input.label }])} />
            : <Button variant="ghost" className="px-2" onClick={diagnostics}>Open in diagnostics</Button>}
        </li>)}</ul></section>}

      {x.reconciliation.equal !== null && <section aria-labelledby={`${titleId}-rec`}><h3 id={`${titleId}-rec`} className={H3}>Reconciliation</h3>
        <dl className={DL}><dt>Compat net profit</dt><dd className={DD}><MoneyText value={x.reconciliation.np_compat} /></dd>
          <dt>Contribution net profit</dt><dd className={DD}><MoneyText value={x.reconciliation.np_cm} /></dd></dl>
        {x.reconciliation.equal
          ? <Badge tone="success" label="Both views equal ✓" />
          : <Badge tone="danger" label="Views differ" />}
      </section>}

      <section aria-labelledby={`${titleId}-src`}><h3 id={`${titleId}-src`} className={H3}>Source rows</h3>
        <dl className={DL}>{SOURCE_LABELS.map(([key, text]) => <div key={key} className="contents">
          <dt>{text}</dt><dd className={DD}>{x.sources[key]}</dd></div>)}</dl>
        {x.sources.sample.length > 0 && <ul className="m-0 mb-2 list-none p-0 text-xs text-muted">{x.sources.sample.slice(0, 20).map((s, i) =>
          <li key={`${s.kind}-${s.ref}-${i}`}>{s.day} · {s.kind} · <code className="font-code">{s.ref}</code></li>)}</ul>}
        <p className={SMALL}>FX rates used: {x.fx_rate_ids.length ? x.fx_rate_ids.length : 'none'} · Data as of{' '}
          {x.data_as_of ? <When value={x.data_as_of} tz={VIEWER_TZ} /> : 'no source records'}</p>
      </section>

      <div className="flex flex-wrap items-center gap-3">
        <Button variant="secondary" icon={<Copy size={16} aria-hidden="true" />} onClick={() => void copy()}>Copy explanation</Button>
        <span role="status" className="text-xs text-muted">{copied}</span>
      </div>
    </div>}
  </dialog>;
}

/** "How is this calculated?" (Info icon): opens SCR-129 with the current report filters. */
export function LineageButton({ metric, label, basis, period }: LineageButtonProps) {
  const session = useContext(LineageContext);
  const { filter } = useReportFilter();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLButtonElement>(null);
  const opened = useRef(false);
  // Focus returns to the invoking button once the modal drawer has left the DOM.
  useEffect(() => { if (open) opened.current = true; else if (opened.current) ref.current?.focus(); }, [open]);
  if (session.preview || !session.workspace) return null;
  return <>
    <IconButton ref={ref} label={`How is ${label} calculated?`} icon={<Info size={16} aria-hidden="true" />}
      className="align-middle hover:text-accent" onClick={() => setOpen(true)} />
    {open && <LineageDrawer metric={metric} label={label} basis={basis}
      filter={period ? { ...filter, period, from: '', to: '' } : filter} onClose={() => setOpen(false)} />}
  </>;
}
