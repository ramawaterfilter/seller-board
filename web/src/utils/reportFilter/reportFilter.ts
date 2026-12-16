/* Global report filter (replica M1). Lives in the URL query so a view can be shared.
   Values are keys only: period boundaries are computed server-side in the store
   timezone, amounts are never computed here. */
export interface ReportFilter {
  entity: string;   // 'consolidated' or a ws.legal_entity id
  channel: string;  // '' = all channels; otherwise the rule-13 channel enum
  store: string;    // '' = all stores of the entity/channel; otherwise a ws.store id
  period: string;   // one of PERIODS
  from: string;     // YYYY-MM-DD, only for period=custom
  to: string;
  currency: string; // '' = workspace reporting currency
}

export const PERIODS: [string, string][] = [
  ['today', 'Today'],
  ['yesterday', 'Yesterday'],
  ['mtd', 'Month to date'],
  ['last_month', 'Last month'],
  ['all', 'All available dates'],
  ['custom', 'Custom dates'],
];

export const DEFAULT_FILTER: ReportFilter = {
  entity: 'consolidated', channel: '', store: '', period: 'mtd', from: '', to: '', currency: '',
};

const KEYS = Object.keys(DEFAULT_FILTER) as (keyof ReportFilter)[];
const DATE = /^\d{4}-\d{2}-\d{2}$/;

export function parseFilter(search: string): ReportFilter {
  const query = new URLSearchParams(search);
  const filter = { ...DEFAULT_FILTER };
  for (const key of KEYS) {
    const value = query.get(key);
    if (value !== null) filter[key] = value;
  }
  if (!PERIODS.some(([key]) => key === filter.period)) filter.period = DEFAULT_FILTER.period;
  if (filter.period !== 'custom' || !DATE.test(filter.from) || !DATE.test(filter.to)) {
    filter.from = ''; filter.to = '';
    if (filter.period === 'custom') filter.period = DEFAULT_FILTER.period;
  }
  return filter;
}

/** Query string with defaults omitted ('' when everything is default). */
export function filterQuery(filter: ReportFilter): string {
  const query = new URLSearchParams();
  for (const key of KEYS) if (filter[key] !== DEFAULT_FILTER[key]) query.set(key, filter[key]);
  const text = query.toString();
  return text ? `?${text}` : '';
}

/** API read query (no '?'): defaults omitted except period, which is always sent, then `extra`. */
export function reportQuery(filter: ReportFilter, extra: Record<string, string> = {}): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(filter) as [keyof ReportFilter, string][]) {
    if (value !== DEFAULT_FILTER[key] || key === 'period') query.set(key, value);
  }
  for (const [key, value] of Object.entries(extra)) query.set(key, value);
  return query.toString();
}
