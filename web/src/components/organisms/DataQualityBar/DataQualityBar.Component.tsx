/* Layer: organisms > DataQualityBar. Purpose: SCR-130 data freshness & completeness bar (F-B14,
   REQ-081). Server-computed checks only: null count / amount / share render nothing (never 0).
   The expanded flag is the only value kept as a preference (`rci.quality.expanded`). */
import { useEffect, useRef, useState } from 'react';
import { ChevronDown, ChevronUp, CircleCheck, Info, ListChecks, OctagonX, TriangleAlert, type LucideIcon } from 'lucide-react';
import { Badge, type BadgeTone } from '../../atoms/Badge';
import { Money } from '../../atoms/Money';
import { When } from '../../atoms/When';
import { useApiGet } from '../../../hooks/useApiGet';
import { usePreference } from '../../../hooks/usePreference';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { MissingData } from '../MissingData';
import { ROUTES, type ScreenId } from '../../../routes';
import { cx } from '../../../utils/cx';
import { percent } from '../../../utils/format';
import { reportQuery } from '../../../utils/reportFilter';
import type { DataQuality, DataQualityBarProps, Severity } from './DataQualityBar.Types';

const SOURCE_LABELS: Record<string, string> = { orders: 'Orders', fees: 'Fees', ad_spend: 'Ad spend', connector: 'Connector sync', fx_rates: 'FX rates' };
const KEY = 'rci.quality.expanded';
const SEVERITY: Record<Severity, { Icon: LucideIcon; text: string; chip: string; icon: string }> = {
  error: { Icon: OctagonX, text: 'Error', chip: 'border-danger/40', icon: 'text-danger' },
  warning: { Icon: TriangleAlert, text: 'Warning', chip: 'border-warning/40', icon: 'text-warning' },
  info: { Icon: Info, text: 'Info', chip: 'border-line', icon: 'text-info' },
};
const FOCUS = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent';
// Sync instants carry no store; show them in the viewer's own timezone, named explicitly.
const VIEWER_TZ = Intl.DateTimeFormat().resolvedOptions().timeZone;

export function DataQualityBar({ workspace, preview, onSessionExpired, go, note, renderCogsUpload, renderCourierUpload, mapSku }: DataQualityBarProps) {
  const { filter } = useReportFilter();
  const live = !preview && !!workspace;
  const quality = useApiGet<DataQuality>(live ? `/data-quality?${reportQuery(filter)}` : null, workspace, onSessionExpired);
  const [stored, store] = usePreference(KEY);
  const expanded = stored === '1';
  const [announcement, setAnnouncement] = useState('');
  const [missing, setMissing] = useState(false);
  const announced = useRef<number | null>(null);
  const data = quality.data;

  useEffect(() => {
    if (!data) return;
    const n = data.issue_count;
    if (n > 0 && n !== announced.current) setAnnouncement(`Data quality: ${n} ${n === 1 ? 'issue' : 'issues'} detected`);
    announced.current = n;
  }, [data]);

  if (!live) {
    return <div role="status" aria-label="Data quality"
      className="mb-6 flex flex-wrap items-center gap-3 rounded-lg border border-line bg-surface px-3 py-2 text-xs text-muted">
      <span>Data quality</span><span>{note ?? 'No open issues'}</span></div>;
  }

  const pill: { tone: BadgeTone; text: string } | null = !data ? null : data.status === 'error'
    ? { tone: 'danger', text: 'Source error' }
    : data.status === 'issues'
      ? { tone: 'warning', text: `${data.issue_count} ${data.issue_count === 1 ? 'issue' : 'issues'}` }
      : { tone: 'success', text: 'Fresh' };

  return <section aria-label="Data quality"
    className="mb-6 flex flex-wrap items-center gap-3 rounded-lg border border-line bg-surface px-3 py-2 text-sm text-muted">
    <span className="text-xs">Data quality</span>
    <p className="sr-only" aria-live="polite">{announcement}</p>
    {quality.error && <span className="text-xs">Data quality unavailable</span>}
    {!data && !quality.error && <span className="text-xs" role="status">Checking data quality…</span>}
    {pill && <button type="button" aria-expanded={expanded} aria-controls="dq-details" onClick={() => store(expanded ? '0' : '1')}
      className={cx('inline-flex min-h-11 cursor-pointer items-center gap-1 rounded-md px-1 text-muted hover:bg-surface-alt '
        + 'transition-colors duration-150 ease-standard', FOCUS)}>
      <Badge tone={pill.tone} label={pill.text} />
      <span className="sr-only">{expanded ? ', hide details' : ', show details'}</span>
      {expanded ? <ChevronUp size={16} aria-hidden="true" /> : <ChevronDown size={16} aria-hidden="true" />}</button>}
    {data && data.issue_count > 0 && <button type="button" onClick={() => setMissing(true)}
      className={cx('inline-flex min-h-11 cursor-pointer items-center gap-1 rounded-md px-2 text-sm text-text underline underline-offset-2 '
        + 'hover:bg-surface-alt transition-colors duration-150 ease-standard', FOCUS)}>
      <ListChecks size={16} aria-hidden="true" />Missing data</button>}
    {data && <MissingData open={missing} onClose={() => setMissing(false)} workspace={workspace} onSessionExpired={onSessionExpired}
      query={reportQuery(filter)} checks={data.checks} go={go} onChanged={quality.retry}
      renderCogsUpload={renderCogsUpload} renderCourierUpload={renderCourierUpload} mapSku={mapSku} />}
    {data && expanded && <div id="dq-details" className="grid basis-full gap-3">
      {data.checks.length > 0 && <ul className="m-0 flex list-none flex-wrap gap-2 p-0" aria-label="Data quality checks">
        {data.checks.map(check => {
          const { Icon, text, chip, icon } = SEVERITY[check.severity] ?? SEVERITY.info;
          const target = check.screen && check.screen in ROUTES ? check.screen as ScreenId : null;
          const body = <>
            <Icon size={16} className={icon} aria-hidden="true" /><span>{check.label}{check.source ? ` · ${check.source}` : ''}</span>
            {check.count !== null && <span data-value className="font-medium tabular-nums">{check.count}</span>}
            {check.amount && <span data-value className="font-medium"><Money value={check.amount.amount} currency={check.amount.currency} /></span>}
            {check.share !== null && <span data-value className="font-medium tabular-nums">{percent(check.share)}</span>}
            <span className="text-xs text-muted">{text}</span></>;
          return <li key={check.code} title={check.detail}
            className={cx('inline-flex min-h-11 items-center gap-2 rounded-md border bg-surface-alt text-sm text-text', chip, !target && 'px-3')}>
            {target ? <button type="button" onClick={() => go(target)}
              className={cx('inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-md px-3 underline underline-offset-2 '
                + 'hover:bg-surface transition-colors duration-150 ease-standard', FOCUS)}>{body}</button> : body}</li>;
        })}</ul>}
      {data.sources.length > 0 && <div><h2 className="m-0 mb-1 text-sm font-medium text-text">Last update</h2>
        <ul className="m-0 flex list-none flex-wrap gap-2 p-0">{data.sources.map(s => <li key={`${s.store_id}-${s.source}`}
          className={cx('inline-flex items-center gap-1 text-sm', s.status === 'FRESH' ? 'text-muted' : 'text-warning')}>
          {s.status === 'FRESH' ? <CircleCheck size={16} aria-hidden="true" /> : <TriangleAlert size={16} aria-hidden="true" />}
          <span>{s.store_name} · {SOURCE_LABELS[s.source] ?? s.source} · </span>
          {s.age_hours !== null && <span>{Math.round(s.age_hours)} h ago · </span>}
          <When value={s.last} tz={VIEWER_TZ} />
          <span className="text-xs">{s.status === 'STALE' ? `stale ${s.age_hours !== null ? `${Math.round(s.age_hours)} h` : ''}`
            : s.status === 'MISSING' ? 'missing' : 'fresh'}</span></li>)}</ul></div>}
      {!data.checks.length && !data.sources.length && <span className="text-xs">No open issues</span>}
    </div>}
  </section>;
}
