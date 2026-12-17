import { useState, type FormEvent } from 'react';
import { Plus, Upload } from 'lucide-react';
import { send } from '../../../services/http';
import { AMOUNT_PATTERN } from '../../../services/costs';
import { useApiGet } from '../../../hooks/useApiGet';
import { useRunner } from '../../../hooks/useRunner';
import { useFormCurrency } from '../../../hooks/useWorkspaceDirectory';
import { Badge, Button, Input, MoneyText, Select, Textarea } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import type { AdAccount, AdSpendProps, ImportProblem, ImportResult, MonthResult, SpendMonth, StoreRow } from './AdSpend.Types';

/* Manual ad spend (WP-37, REQ-117; CALC-079): a tab of Indirect expenses (SCR-030). Spend only.
   Monthly totals are spread evenly over the month's days by the server; every manual day is an
   estimate ("est.") and an API-reported day of the same account always wins. */
const PLATFORM_LABELS: Record<string, string> = {
  google_ads: 'Google Ads', meta_ads: 'Meta Ads', amazon_ads: 'Amazon Ads', tiktok_ads: 'TikTok Ads', csv_other: 'Other',
};
const PROBLEMS: DataColumn<ImportProblem & { i: number }>[] = [
  { key: 'row', header: 'Row', rowHeader: true, cell: e => e.row },
  { key: 'field', header: 'Field', cell: e => e.field },
  { key: 'message', header: 'Problem', cell: e => e.message },
];
const NEW_ACCOUNT = { name: '', platform: 'google_ads', store_id: '', currency: '' };

function importSummary(r: ImportResult) {
  const base = `${r.valid_rows} valid rows · ${r.errors.length} problems`;
  if (r.written_days == null) return base;
  return `${base} · ${r.written_days} days written · ${r.unchanged_days} unchanged`
    + (r.superseded_days ? ` · ${r.superseded_days} kept from the API` : '');
}

export function AdSpend(p: AdSpendProps) {
  const off = p.preview || !p.workspace;
  const accounts = useApiGet<{ items: AdAccount[] }>(off ? null : '/ad-spend/accounts', p.workspace, p.onSessionExpired);
  const months = useApiGet<{ items: SpendMonth[] }>(off ? null : '/ad-spend/months', p.workspace, p.onSessionExpired);
  const stores = useApiGet<{ stores: StoreRow[] }>(off ? null : '/stores', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, () => { accounts.retry(); months.retry(); });
  const [account, setAccount] = useState(NEW_ACCOUNT);
  const [entry, setEntry] = useState({ account_id: '', month: '', amount: '' });
  const [saved, setSaved] = useState<MonthResult | null>(null);
  const [file, setFile] = useState({ name: 'ad-spend.csv', content: '' });
  const [result, setResult] = useState<ImportResult | null>(null);
  const [validated, setValidated] = useState('');
  const [confirming, setConfirming] = useState('');
  const currency = useFormCurrency(account.currency, account.store_id);
  if (p.preview) return <EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to enter ad spend." />;

  const active = (accounts.data?.items ?? []).filter(a => a.status === 'active');
  function addAccount(event: FormEvent) {
    event.preventDefault();
    void run(() => send('POST', '/ad-spend/accounts', p.workspace, p.csrf, { ...account, currency: currency.value }))
      .then(ok => { if (ok) setAccount(NEW_ACCOUNT); });
  }
  function saveMonth(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      setSaved(await send<MonthResult>('PUT', `/ad-spend/accounts/${entry.account_id}/months/${entry.month}`,
        p.workspace, p.csrf, { amount: entry.amount }));
    });
  }
  const runImport = (mode: 'validate_only' | 'commit') => void run(async () => {
    const r = await send<ImportResult>('POST', '/ad-spend/import', p.workspace, p.csrf, { mode, file_name: file.name, content: file.content });
    setResult(r); setValidated(mode === 'validate_only' && !r.errors.length ? file.content : '');
  });

  const accountColumns: DataColumn<AdAccount>[] = [
    { key: 'name', header: 'Account', rowHeader: true, cell: a => a.name },
    { key: 'platform', header: 'Platform', cell: a => PLATFORM_LABELS[a.platform] ?? a.platform },
    { key: 'store', header: 'Store', cell: a => a.store_name },
    { key: 'currency', header: 'Currency', cell: a => a.currency },
    { key: 'status', header: 'Status', cell: a => <Badge tone={a.status === 'active' ? 'success' : 'warning'} label={a.status} /> },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: a => !p.readOnly && <Button variant="secondary" disabled={busy}
      aria-label={`${a.status === 'active' ? 'Pause' : 'Resume'} ${a.name}`}
      onClick={() => void run(() => send('PATCH', `/ad-spend/accounts/${a.id}`, p.workspace, p.csrf,
        { status: a.status === 'active' ? 'paused' : 'active', revision: a.revision }))}>
      {a.status === 'active' ? 'Pause' : 'Resume'}</Button> },
  ];
  const monthKey = (m: SpendMonth) => `${m.account_id}:${m.month}`;
  const monthColumns: DataColumn<SpendMonth>[] = [
    { key: 'account', header: 'Account', rowHeader: true, cell: m => m.account_name },
    { key: 'month', header: 'Month', cell: m => m.month },
    { key: 'total', header: 'Spend', align: 'right', cell: m => <span className="inline-flex items-center gap-2">
      <MoneyText value={m.total} />{m.estimate && <Badge tone="info" label="est." />}</span> },
    { key: 'days', header: 'Days', align: 'right', cell: m => m.days },
    { key: 'source', header: 'Source', cell: m => (m.estimate ? (m.api_days ? 'Manual + API' : 'Manual (estimate)') : 'API') },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: m => !p.readOnly && m.estimate && (confirming === monthKey(m)
      ? <Button variant="danger" disabled={busy} onClick={() => void run(() =>
          send('DELETE', `/ad-spend/accounts/${m.account_id}/months/${m.month}`, p.workspace, p.csrf)).then(() => setConfirming(''))}>
          Confirm delete</Button>
      : <Button variant="secondary" onClick={() => setConfirming(monthKey(m))}>
          Delete<span className="sr-only"> {m.account_name} {m.month}</span></Button>) },
  ];

  return <div className="flex flex-col gap-4">
    <Notice tone="warning">If your ad spend is also entered as an indirect expense, delete that expense, or it counts twice.</Notice>
    {p.readOnly && <Notice tone="warning">Read only: this workspace is a demo or your role cannot edit costs</Notice>}
    {(error || accounts.error || months.error) && <ErrorState message={error || accounts.error || months.error!} />}

    <Panel title="Ad accounts" flush footer="Spend only: no ad platform is contacted. Each account feeds one store.">
      <DataTable caption="Manual ad accounts" columns={accountColumns} rows={accounts.data?.items ?? []} rowKey={a => a.id}
        loading={accounts.loading && !accounts.data}
        empty={{ title: 'No manual ad accounts', detail: 'Add the ad account whose spend you want to enter.' }} />
      {!p.readOnly && <form aria-label="Add ad account" onSubmit={addAccount} className="grid items-end gap-4 p-4 sm:grid-cols-2 sm:p-5 lg:grid-cols-5">
        <Field label="Account name">{c => <Input {...c} required maxLength={80} value={account.name}
          onChange={e => setAccount({ ...account, name: e.target.value })} />}</Field>
        <Field label="Platform">{c => <Select {...c} value={account.platform} onChange={e => setAccount({ ...account, platform: e.target.value })}>
          {Object.entries(PLATFORM_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
        <Field label="Store">{c => <Select {...c} required value={account.store_id} onChange={e => setAccount({ ...account, store_id: e.target.value })}>
          <option value="">Choose store</option>
          {(stores.data?.stores ?? []).filter(s => s.active).map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</Select>}</Field>
        <Field label="Account currency">{c => <Select {...c} required value={currency.value} onChange={e => setAccount({ ...account, currency: e.target.value })}>
          {currency.options.map(cur => <option key={cur} value={cur}>{cur || 'Choose currency'}</option>)}</Select>}</Field>
        <div><Button type="submit" variant="secondary" loading={busy} icon={<Plus size={16} aria-hidden="true" />}>Add account</Button></div>
      </form>}
    </Panel>

    {!p.readOnly && <form aria-label="Monthly total" onSubmit={saveMonth}>
      <Panel title="Monthly total" footer="Spread evenly over the days of the month in the store's time zone; saving the month again replaces it. Shown as est. until the platform's own spend arrives.">
        <div className="grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Ad account">{c => <Select {...c} required value={entry.account_id} onChange={e => setEntry({ ...entry, account_id: e.target.value })}>
            <option value="">Choose account</option>
            {active.map(a => <option key={a.id} value={a.id}>{a.name} ({a.currency})</option>)}</Select>}</Field>
          <Field label="Month">{c => <Input {...c} type="month" required value={entry.month}
            onChange={e => setEntry({ ...entry, month: e.target.value })} />}</Field>
          <Field label="Total spend">{c => <Input {...c} required inputMode="decimal" pattern={AMOUNT_PATTERN} value={entry.amount}
            onChange={e => setEntry({ ...entry, amount: e.target.value.trim() })} />}</Field>
          <div><Button type="submit" loading={busy}>Save</Button></div>
        </div>
        {saved && <Notice tone="success" className="mt-4">
          <span className="inline-flex flex-wrap items-center gap-2">{saved.month}: <MoneyText value={saved.total} /><Badge tone="info" label="est." />
            {saved.written_days} days written{saved.superseded_days ? `, ${saved.superseded_days} kept from the API` : ''}</span></Notice>}
      </Panel>
    </form>}

    <Panel title="Import daily spend (CSV)"
      footer="Columns: date, account, amount, currency (account = the account name or id; currency = the account's). Validation writes nothing; applying the same file again changes nothing. Cells starting with = + or @ are refused.">
      <div className="flex max-w-3xl flex-col gap-4">
        <Field label="CSV file">{c => <Input {...c} type="file" accept=".csv,text/csv" disabled={p.readOnly}
          onChange={e => { const f = e.target.files?.[0]; if (f) void f.text().then(content => { setFile({ name: f.name, content }); setResult(null); }); }} />}</Field>
        <Field label="CSV content">{c => <Textarea {...c} mono rows={5} disabled={p.readOnly} value={file.content}
          placeholder="date,account,amount,currency" onChange={e => { setFile({ ...file, content: e.target.value }); setResult(null); }} />}</Field>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" disabled={busy || p.readOnly || !file.content} onClick={() => runImport('validate_only')}>Validate rows</Button>
          <Button disabled={busy || p.readOnly || !validated || validated !== file.content} icon={<Upload size={16} aria-hidden="true" />}
            onClick={() => runImport('commit')}>Apply spend</Button>
        </div>
      </div>
    </Panel>
    {result && <Panel title="Import result" flush={result.errors.length > 0}>
      <Notice tone={result.errors.length ? 'warning' : 'success'} className={result.errors.length ? 'mx-4 sm:mx-5' : undefined}>
        {importSummary(result)}</Notice>
      {result.errors.length > 0 && <DataTable caption="Problems" columns={PROBLEMS} rows={result.errors.map((e, i) => ({ ...e, i }))}
        rowKey={e => String(e.i)} className="mt-4" />}
    </Panel>}

    <Panel title="Entered months" flush>
      <DataTable caption="Ad spend by account and month" columns={monthColumns} rows={months.data?.items ?? []} rowKey={monthKey}
        loading={months.loading && !months.data}
        empty={{ title: 'No ad spend entered', detail: 'Monthly totals and imported days appear here.' }} />
    </Panel>
  </div>;
}
