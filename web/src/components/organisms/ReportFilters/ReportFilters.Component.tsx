/* Layer: organisms > ReportFilters. Purpose: the store / period / currency row on reporting
   screens, bound to the URL report filter. Store choices follow the entity and channel filters. */
import { useReportFilter } from '../../../hooks/useReportFilter';
import { PERIODS } from '../../../utils/reportFilter';
import { Input } from '../../atoms/Input';
import { Select } from '../../atoms/Select';
import { Field } from '../../molecules/Field';
import type { ReportFiltersProps } from './ReportFilters.Types';

const CELL = 'min-w-35 flex-1 sm:max-w-56';

export function ReportFilters({ directory }: ReportFiltersProps) {
  const { filter, setFilter } = useReportFilter();
  const stores = directory.stores.filter(s => (filter.entity === 'consolidated' || s.legal_entity_id === filter.entity)
    && (!filter.channel || s.channel === filter.channel));
  const currencies = [...new Set([directory.reportingCurrency, ...stores.map(s => s.currency)].filter(Boolean))];
  return <section aria-label="Report filters" className="flex flex-wrap items-end justify-end gap-3">
    <Field label="Store / account" className={CELL}>{p =>
      <Select {...p} value={filter.store} onChange={e => setFilter({ store: e.target.value })}>
        <option value="">All stores / accounts</option>
        {stores.map(s => <option key={s.id} value={s.id}>{s.name} · {s.market}</option>)}
      </Select>}</Field>
    <Field label="Reporting period" className={CELL}>{p =>
      <Select {...p} value={filter.period} onChange={e => setFilter({ period: e.target.value, from: '', to: '' })}>
        {PERIODS.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </Select>}</Field>
    {filter.period === 'custom' && <>
      <Field label="From" className={CELL}>{p =>
        <Input {...p} type="date" value={filter.from} onChange={e => setFilter({ from: e.target.value })} />}</Field>
      <Field label="To" className={CELL}>{p =>
        <Input {...p} type="date" value={filter.to} min={filter.from || undefined}
          onChange={e => setFilter({ to: e.target.value })} />}</Field></>}
    <Field label="Reporting currency" className={CELL}>{p =>
      <Select {...p} value={filter.currency} onChange={e => setFilter({ currency: e.target.value })}>
        <option value="">{directory.reportingCurrency ? `${directory.reportingCurrency} (workspace)` : 'Workspace default'}</option>
        {currencies.filter(c => c !== directory.reportingCurrency).map(c => <option key={c} value={c}>{c}</option>)}
      </Select>}</Field>
  </section>;
}
