import { DEFAULT_FILTER, type ReportFilter } from '../../utils/reportFilter';

/** /profit/<endpoint> path with the report filter (defaults omitted, period always sent). */
export function profitPath(endpoint: string, filter: ReportFilter, extra: Record<string, string> = {}) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(filter) as [keyof ReportFilter, string][]) {
    if (value !== DEFAULT_FILTER[key] || key === 'period') query.set(key, value);
  }
  for (const [key, value] of Object.entries(extra)) query.set(key, value);
  return `/profit/${endpoint}?${query.toString()}`;
}
