import { reportQuery, type ReportFilter } from '../../utils/reportFilter';

/** /profit/<endpoint> path with the report filter (defaults omitted, period always sent). */
export function profitPath(endpoint: string, filter: ReportFilter, extra: Record<string, string> = {}) {
  return `/profit/${endpoint}?${reportQuery(filter, extra)}`;
}
