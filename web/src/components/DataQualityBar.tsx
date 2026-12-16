import { useEffect, useRef, useState } from 'react';
import { readPreference, writePreference } from '../services/storage';
import {
  ChevronDown, ChevronUp, CircleCheck, Info, OctagonX, TriangleAlert, type LucideIcon,
} from 'lucide-react';
import { percent } from '../utils/format';
import { profitPath, type MoneyValue } from '../services/profit';
import { useApiGet } from '../hooks/useApiGet';
import { ROUTES, type ScreenId } from '../routes';
import { useReportFilter } from '../hooks/useReportFilter';
import { Money } from './ui/Money';
import { DataQualityBarSlot } from './ui/DataQualityBarSlot';
import { When } from './ui/When';

const SOURCE_LABELS: Record<string, string> = { orders: 'Orders', fees: 'Fees', ad_spend: 'Ad spend', connector: 'Connector sync', fx_rates: 'FX rates' };

/* SCR-130 data freshness & completeness bar (F-B14, REQ-081). Server-computed checks only:
   null count / amount / share render nothing (never 0). The expanded flag is the only
   value kept as a preference (`rci.quality.expanded`, services/storage). */

type Severity = 'error' | 'warning' | 'info';
export interface QualityCheck {
  code: string; label: string; severity: Severity; count: number | null; amount: MoneyValue | null;
  share: string | null; detail: string; screen: string | null; source: string | null;
}
export interface SourceFreshness {
  source: string; store_id: string; store_name: string; last: string | null; age_hours: number | null;
  status: 'FRESH' | 'STALE' | 'MISSING';
}
export interface DataQuality {
  status: 'fresh' | 'issues' | 'error'; issue_count: number; from: string; to: string; currency: string;
  checks: QualityCheck[]; sources: SourceFreshness[];
}

const KEY = 'rci.quality.expanded';
const SEVERITY: Record<Severity, { Icon: LucideIcon; text: string }> = {
  error: { Icon: OctagonX, text: 'Error' }, warning: { Icon: TriangleAlert, text: 'Warning' },
  info: { Icon: Info, text: 'Info' },
};
// Sync instants carry no store; show them in the viewer's own timezone, named explicitly.
const VIEWER_TZ = Intl.DateTimeFormat().resolvedOptions().timeZone;

const readExpanded = () => readPreference(KEY) === '1';

export function DataQualityBar({ workspace, preview, onSessionExpired, go, note }: {
  workspace: string; preview: boolean; onSessionExpired: () => void; go: (screen: ScreenId) => void; note?: string;
}) {
  const { filter } = useReportFilter();
  const live = !preview && !!workspace;
  const path = live ? `/data-quality?${profitPath('', filter).split('?')[1]}` : null;
  const quality = useApiGet<DataQuality>(path, workspace, onSessionExpired);
  const [expanded, setExpanded] = useState(readExpanded);
  const [announcement, setAnnouncement] = useState('');
  const announced = useRef<number | null>(null);
  const data = quality.data;

  useEffect(() => {
    if (!data) return;
    const n = data.issue_count;
    if (n > 0 && n !== announced.current) setAnnouncement(`Data quality: ${n} ${n === 1 ? 'issue' : 'issues'} detected`);
    announced.current = n;
  }, [data]);

  if (!live) return <DataQualityBarSlot note={note} />;

  function toggle() {
    const next = !expanded;
    setExpanded(next);
    writePreference(KEY, next ? '1' : '0');
  }

  const pill = !data ? null : data.status === 'error'
    ? { Icon: OctagonX, text: 'Source error', tone: 'danger' }
    : data.status === 'issues'
      ? { Icon: TriangleAlert, text: `${data.issue_count} ${data.issue_count === 1 ? 'issue' : 'issues'}`, tone: 'warning' }
      : { Icon: CircleCheck, text: 'Fresh', tone: 'success' };

  return <section className="quality-bar dq-bar" aria-label="Data quality">
    <span className="tiny muted dq-caption">Data quality</span>
    <p className="sr-only" aria-live="polite">{announcement}</p>
    {quality.error && <span className="tiny">Data quality unavailable</span>}
    {!data && !quality.error && <span className="tiny muted" role="status">Checking data quality…</span>}
    {pill && <button type="button" className={`dq-pill outline-badge badge-${pill.tone}`} aria-expanded={expanded}
      aria-controls="dq-details" onClick={toggle}>
      <pill.Icon size={14} aria-hidden="true" />{pill.text}
      <span className="sr-only">{expanded ? ', hide details' : ', show details'}</span>
      {expanded ? <ChevronUp size={14} aria-hidden="true" /> : <ChevronDown size={14} aria-hidden="true" />}</button>}
    {data && expanded && <div id="dq-details" className="dq-details">
      {data.checks.length > 0 && <ul className="dq-chips" aria-label="Data quality checks">
        {data.checks.map(check => {
          const { Icon, text } = SEVERITY[check.severity] ?? SEVERITY.info;
          const target = check.screen && check.screen in ROUTES ? check.screen as ScreenId : null;
          const body = <>
            <Icon size={14} aria-hidden="true" /><span className="dq-label">{check.label}{check.source ? ` · ${check.source}` : ''}</span>
            {check.count !== null && <span className="dq-value">{check.count}</span>}
            {check.amount && <Money value={check.amount.amount} currency={check.amount.currency} className="dq-value" />}
            {check.share !== null && <span className="dq-value">{percent(check.share)}</span>}
            <span className="dq-severity">{text}</span></>;
          return <li key={check.code} className={`dq-chip dq-${check.severity}`} title={check.detail}>
            {target ? <button type="button" className="dq-chip-link" onClick={() => go(target)}>{body}</button> : body}</li>;
        })}</ul>}
      {data.sources.length > 0 && <div className="dq-sources"><h2 className="dq-heading">Last update</h2>
        <ul>{data.sources.map(s => <li key={`${s.store_id}-${s.source}`}
          className={s.status === 'FRESH' ? undefined : 'dq-stale'}>
          {s.status === 'FRESH' ? <CircleCheck size={13} aria-hidden="true" /> : <TriangleAlert size={13} aria-hidden="true" />}
          <span>{s.store_name} · {SOURCE_LABELS[s.source] ?? s.source} · </span>
          {s.age_hours !== null && <span>{Math.round(s.age_hours)} h ago · </span>}
          <When value={s.last} tz={VIEWER_TZ} />
          <span className="dq-severity">{s.status === 'STALE' ? `stale ${s.age_hours !== null ? `${Math.round(s.age_hours)} h` : ''}`
            : s.status === 'MISSING' ? 'missing' : 'fresh'}</span></li>)}</ul></div>}
      {!data.checks.length && !data.sources.length && <span className="tiny muted">No open issues</span>}
    </div>}
  </section>;
}
