import { createContext, useContext } from 'react';
import { DEFAULT_FILTER, type ReportFilter } from '../../utils/reportFilter';

/* The report filter lives in the URL; this context hands it and its setter to screens. */
export interface FilterContextValue { filter: ReportFilter; setFilter: (next: Partial<ReportFilter>) => void }
export const FilterContext = createContext<FilterContextValue>({
  filter: DEFAULT_FILTER, setFilter: () => undefined,
});
export const useReportFilter = () => useContext(FilterContext);
