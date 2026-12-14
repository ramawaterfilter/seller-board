import { useState, type FormEvent, type ReactNode } from 'react';
import Decimal from 'decimal.js';
import { Plus, TriangleAlert } from 'lucide-react';
import { ApiError } from '../../api';
import { EmptyState, ErrorState } from '../../components/ui';
import { AMOUNT_PATTERN, send } from '../../costsApi';
import { useApiGet, type MoneyValue } from '../../profitApi';
import { MoneyText, percent } from '../profit/format';
import { CourierActuals } from './Courier';

/* SCR-033 shipping + pick & pack profiles with the per-store mixed-order policy (CALC-020 /
   CALC-021) and return costs with country surcharges (CALC-077), and SCR-135 payment-fee rules per gateway (CALC-022). Profiles are effective-dated:
   a change is a new profile from a later date. Every figure is an estimate until an actual
   (courier invoice, gateway fee) replaces it (CALC-105). Percentages go out as fractions. */
export interface Profile {
  id: string; store_id: string | null; variant_id: string | null; kind: 'shipping' | 'pick_pack'; name: string;
  cost_per_unit: MoneyValue | null; per_order: MoneyValue | null; per_item: MoneyValue | null;
  first_x: number | null; first_x_rate: MoneyValue | null; starts_on: string; ends_on: string | null; revision: number;
}
export interface Rule {
  id: string; store_id: string | null; payment_method: 'any' | 'prepaid' | 'cod'; name: string; mode: 'rule' | 'auto';
  platform_pct: string; gateway_pct: string; fixed_fee: MoneyValue; starts_on: string; ends_on: string | null; revision: number;
}
interface StorePolicy { id: string; name: string; shipping_policy: 'sum' | 'highest'; revision: number }
interface Props { workspace: string; csrf: string; preview: boolean; readOnly: boolean; onSessionExpired: () => void }
type Fields = Record<string, string>;

const CURRENCIES = ['INR', 'GBP', 'USD', 'EUR'];
const METHOD_LABELS = { any: 'Any payment', prepaid: 'Prepaid', cod: 'Cash on delivery' };
const fraction = (pct: string) => new Decimal(pct || '0').dividedBy(100).toString();
const dates = (f: Fields) => ({ starts_on: f.starts_on, ends_on: f.ends_on || null });

/** Shared state + write runner for one editable list (create / delete / policy). */
function useWriter(props: Props, refresh: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function run(action: () => Promise<unknown>) {
    setBusy(true); setError('');
    try { await action(); refresh(); return true; }
    catch (err) {
      if (err instanceof ApiError && err.status === 401) props.onSessionExpired();
      else setError(err instanceof Error ? err.message : 'The change could not be saved.');
      if (err instanceof ApiError && err.status === 409) refresh();
      return false;
    } finally { setBusy(false); }
  }
  return { busy, error, run };
}

function Field({ label, children, wide }: { label: string; children: ReactNode; wide?: boolean }) {
  return <label className={wide ? 'topbar-field wide-field' : 'topbar-field'}><span>{label}</span>{children}</label>;
}

function DateFields({ f, set }: { f: Fields; set: (p: Fields) => void }) {
  return <>
    <Field label="Starts on"><input type="date" required value={f.starts_on ?? ''} onChange={e => set({ starts_on: e.target.value })} /></Field>
    <Field label="Ends on (optional)"><input type="date" value={f.ends_on ?? ''} min={f.starts_on || undefined}
      onChange={e => set({ ends_on: e.target.value })} /></Field>
  </>;
}

function DeleteButton({ name, onConfirm, busy }: { name: string; onConfirm: () => void; busy: boolean }) {
  const [confirming, setConfirming] = useState(false);
  return confirming
    ? <button type="button" className="secondary-button danger-button" disabled={busy} onClick={onConfirm}>Confirm delete</button>
    : <button type="button" className="secondary-button" onClick={() => setConfirming(true)}>Delete<span className="sr-only"> {name}</span></button>;
}

function Gate({ preview, readOnly, children }: { preview: boolean; readOnly: boolean; children: ReactNode }) {
  if (preview) return <section className="panel"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to manage cost profiles." /></section>;
  return <>{readOnly && <div className="connection-notice" role="status"><TriangleAlert size={17} aria-hidden="true" />
    Read only: this workspace is a demo or your role cannot edit costs.</div>}{children}</>;
}

export function ShippingProfiles(props: Props) {
  const { workspace, csrf, preview, readOnly, onSessionExpired } = props;
  const list = useApiGet<{ items: Profile[]; stores: StorePolicy[] }>(preview || !workspace ? null : '/fulfilment-profiles',
    workspace, onSessionExpired);
  const products = useApiGet<{ items: { variant_id: string; sku: string; title: string }[] }>(
    preview || !workspace ? null : '/products', workspace, onSessionExpired);
  const { busy, error, run } = useWriter(props, list.retry);
  const [kind, setKind] = useState<Profile['kind']>('shipping');
  const [f, setF] = useState<Fields>({ currency: 'INR' });
  const set = (p: Fields) => setF({ ...f, ...p });
  const stores = list.data?.stores ?? [];
  const storeName = (id: string | null) => (id ? stores.find(s => s.id === id)?.name ?? 'One store' : 'All stores');
  const sku = (id: string | null) => (id ? products.data?.items.find(p => p.variant_id === id)?.sku ?? 'One product' : 'All products');

  function submit(event: FormEvent) {
    event.preventDefault();
    const firstX = f.first_x ? { first_x: Number(f.first_x), first_x_rate: f.first_x_rate } : {};
    const body = { kind, name: f.name, currency: f.currency, store_id: f.store_id || null, ...dates(f),
      ...(kind === 'shipping' ? { cost_per_unit: f.cost_per_unit, variant_id: f.variant_id || null }
        : { per_order: f.per_order, per_item: f.per_item, ...firstX }) };
    void run(() => send('POST', '/fulfilment-profiles', workspace, csrf, body))
      .then(ok => { if (ok) setF({ currency: f.currency }); });
  }
  const table = (k: Profile['kind']) => {
    const items = (list.data?.items ?? []).filter(p => p.kind === k);
    const title = k === 'shipping' ? 'Shipping profiles' : 'Pick & pack profiles';
    return <section className="panel data-table" aria-label={title}>
      <h2 className="panel-title">{title}</h2>
      <div className="table-scroll"><table><caption className="sr-only">{title}</caption>
        <thead><tr><th scope="col">Name</th><th scope="col">Store</th>
          {k === 'shipping' ? <><th scope="col">Product</th><th scope="col" className="numeric">Per unit</th></>
            : <><th scope="col" className="numeric">Per order</th><th scope="col" className="numeric">Per item</th>
              <th scope="col" className="numeric">First items</th></>}
          <th scope="col">Starts</th><th scope="col">Ends</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{items.map(p => <tr key={p.id}>
          <th scope="row">{p.name}</th><td className="tiny">{storeName(p.store_id)}</td>
          {k === 'shipping' ? <><td className="tiny">{sku(p.variant_id)}</td><td className="numeric"><MoneyText value={p.cost_per_unit} /></td></>
            : <><td className="numeric"><MoneyText value={p.per_order} /></td><td className="numeric"><MoneyText value={p.per_item} /></td>
              <td className="numeric">{p.first_x ? <>{p.first_x} at <MoneyText value={p.first_x_rate} /></> : '—'}</td></>}
          <td>{p.starts_on}</td><td>{p.ends_on ?? 'Open'}</td>
          <td>{!readOnly && <DeleteButton name={p.name} busy={busy}
            onConfirm={() => void run(() => send('DELETE', `/fulfilment-profiles/${p.id}?revision=${p.revision}`, workspace, csrf))} />}</td>
        </tr>)}
          {!list.loading && !items.length && <tr><td colSpan={k === 'shipping' ? 7 : 8}><EmptyState title={`No ${title.toLowerCase()}`}
            detail="Without a profile this cost is left out of the P&L; once one exists, orders it does not cover show as unknown." /></td></tr>}
        </tbody></table></div></section>;
  };

  return <Gate preview={preview} readOnly={readOnly}>
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {!readOnly && <form className="panel batch-form" onSubmit={submit} aria-label="Add profile">
      <h2 className="panel-title">Add profile</h2>
      <Field label="Type"><select value={kind} onChange={e => setKind(e.target.value as Profile['kind'])}>
        <option value="shipping">Shipping</option><option value="pick_pack">Pick &amp; pack</option></select></Field>
      <Field label="Name" wide><input required maxLength={120} value={f.name ?? ''} onChange={e => set({ name: e.target.value })} /></Field>
      <Field label="Store"><select value={f.store_id ?? ''} onChange={e => set({ store_id: e.target.value })}>
        <option value="">All stores</option>{stores.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></Field>
      {kind === 'shipping'
        ? <>
          <Field label="Product"><select value={f.variant_id ?? ''} onChange={e => set({ variant_id: e.target.value })}>
            <option value="">All products</option>
            {(products.data?.items ?? []).map(p => <option key={p.variant_id} value={p.variant_id}>{p.sku}</option>)}</select></Field>
          <Field label="Cost per unit"><input required inputMode="decimal" pattern={AMOUNT_PATTERN} value={f.cost_per_unit ?? ''}
            onChange={e => set({ cost_per_unit: e.target.value.trim() })} /></Field></>
        : <>
          <Field label="Per order"><input required inputMode="decimal" pattern={AMOUNT_PATTERN} value={f.per_order ?? ''}
            onChange={e => set({ per_order: e.target.value.trim() })} /></Field>
          <Field label="Per item"><input required inputMode="decimal" pattern={AMOUNT_PATTERN} value={f.per_item ?? ''}
            onChange={e => set({ per_item: e.target.value.trim() })} /></Field>
          <Field label="First items (optional)"><input inputMode="numeric" pattern="^\d{1,5}$" value={f.first_x ?? ''}
            onChange={e => set({ first_x: e.target.value.trim() })} /></Field>
          <Field label="Rate for first items"><input required={!!f.first_x} disabled={!f.first_x} inputMode="decimal"
            pattern={AMOUNT_PATTERN} value={f.first_x_rate ?? ''} onChange={e => set({ first_x_rate: e.target.value.trim() })} /></Field></>}
      <Field label="Currency"><select value={f.currency} onChange={e => set({ currency: e.target.value })}>
        {CURRENCIES.map(c => <option key={c}>{c}</option>)}</select></Field>
      <DateFields f={f} set={set} />
      <button type="submit" className="primary-button" disabled={busy}><Plus size={16} aria-hidden="true" />Add</button>
      <p className="tiny muted">A product profile beats the general one; the latest start date wins. To change a cost, add a
        profile from the new date and end the old one.</p>
    </form>}
    <section className="panel data-table" aria-label="Mixed-order shipping">
      <h2 className="panel-title">Mixed orders</h2>
      <div className="table-scroll"><table><caption className="sr-only">Mixed-order shipping per store</caption>
        <thead><tr><th scope="col">Store</th><th scope="col">Orders with several products</th></tr></thead>
        <tbody>{stores.map(s => <tr key={s.id}><th scope="row">{s.name}</th><td>
          <select aria-label={`Mixed-order shipping for ${s.name}`} value={s.shipping_policy} disabled={readOnly || busy}
            onChange={e => void run(() => send('PATCH', `/stores/${s.id}/shipping-policy`, workspace, csrf,
              { revision: s.revision, shipping_policy: e.target.value }))}>
            <option value="sum">Sum of all products</option><option value="highest">Highest product only</option></select>
        </td></tr>)}</tbody></table></div></section>
    {table('shipping')}
    {table('pick_pack')}
    <ReturnProfiles {...props} stores={stores} />
    <CourierActuals {...props} stores={stores} />
  </Gate>;
}

export function PaymentFees(props: Props) {
  const { workspace, csrf, preview, readOnly, onSessionExpired } = props;
  const list = useApiGet<{ items: Rule[] }>(preview || !workspace ? null : '/payment-fee-rules', workspace, onSessionExpired);
  const stores = useApiGet<{ stores: { id: string; name: string; active: boolean }[] }>(
    preview || !workspace ? null : '/stores', workspace, onSessionExpired);
  const { busy, error, run } = useWriter(props, list.retry);
  const empty: Fields = { currency: 'INR', payment_method: 'any', mode: 'rule' };
  const [f, setF] = useState<Fields>(empty);
  const set = (p: Fields) => setF({ ...f, ...p });
  const storeName = (id: string | null) => (id ? stores.data?.stores.find(s => s.id === id)?.name ?? 'One store' : 'All stores');

  function submit(event: FormEvent) {
    event.preventDefault();
    const body = { name: f.name, store_id: f.store_id || null, payment_method: f.payment_method, mode: f.mode,
      platform_pct: fraction(f.platform_pct), gateway_pct: fraction(f.gateway_pct), fixed_fee: f.fixed_fee || '0',
      currency: f.currency, ...dates(f) };
    void run(() => send('POST', '/payment-fee-rules', workspace, csrf, body)).then(ok => { if (ok) setF(empty); });
  }
  const pctInput = (key: string, label: string) => <Field label={label}>
    <input inputMode="decimal" pattern="^(100(\.0{1,4})?|\d{1,2}(\.\d{1,4})?)$" disabled={f.mode === 'auto'}
      value={f[key] ?? ''} onChange={e => set({ [key]: e.target.value.trim() })} /></Field>;

  return <Gate preview={preview} readOnly={readOnly}>
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {!readOnly && <form className="panel batch-form" onSubmit={submit} aria-label="Add payment-fee rule">
      <h2 className="panel-title">Add payment-fee rule</h2>
      <Field label="Name" wide><input required maxLength={120} value={f.name ?? ''} onChange={e => set({ name: e.target.value })} /></Field>
      <Field label="Store"><select value={f.store_id ?? ''} onChange={e => set({ store_id: e.target.value })}>
        <option value="">All stores</option>
        {(stores.data?.stores ?? []).filter(s => s.active).map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></Field>
      <Field label="Payment"><select value={f.payment_method} onChange={e => set({ payment_method: e.target.value })}>
        {Object.entries(METHOD_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
      <Field label="Mode"><select value={f.mode} onChange={e => set({ mode: e.target.value })}>
        <option value="rule">Estimate with this rule</option><option value="auto">Actual fee only</option></select></Field>
      {pctInput('platform_pct', 'Platform fee (%)')}
      {pctInput('gateway_pct', 'Gateway fee (%)')}
      <Field label="Fixed fee per order"><input inputMode="decimal" pattern={AMOUNT_PATTERN} disabled={f.mode === 'auto'}
        value={f.fixed_fee ?? ''} onChange={e => set({ fixed_fee: e.target.value.trim() })} /></Field>
      <Field label="Currency"><select value={f.currency} onChange={e => set({ currency: e.target.value })}>
        {CURRENCIES.map(c => <option key={c}>{c}</option>)}</select></Field>
      <DateFields f={f} set={set} />
      <button type="submit" className="primary-button" disabled={busy}><Plus size={16} aria-hidden="true" />Add</button>
      <p className="tiny muted">Used only for orders without an actual gateway fee; the actual fee always replaces the
        estimate. The most specific rule (store, then payment type, then latest start) applies.</p>
    </form>}
    <section className="panel data-table" aria-label="Payment-fee rules">
      <div className="table-scroll"><table><caption className="sr-only">Payment-fee rules</caption>
        <thead><tr><th scope="col">Name</th><th scope="col">Store</th><th scope="col">Payment</th><th scope="col">Mode</th>
          <th scope="col" className="numeric">Platform</th><th scope="col" className="numeric">Gateway</th>
          <th scope="col" className="numeric">Fixed</th><th scope="col">Starts</th><th scope="col">Ends</th>
          <th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{(list.data?.items ?? []).map(r => <tr key={r.id}>
          <th scope="row">{r.name}</th><td className="tiny">{storeName(r.store_id)}</td><td>{METHOD_LABELS[r.payment_method]}</td>
          <td>{r.mode === 'auto' ? 'Actual only' : 'Estimate'}</td>
          <td className="numeric">{percent(r.platform_pct, 2)}</td><td className="numeric">{percent(r.gateway_pct, 2)}</td>
          <td className="numeric"><MoneyText value={r.fixed_fee} /></td><td>{r.starts_on}</td><td>{r.ends_on ?? 'Open'}</td>
          <td>{!readOnly && <DeleteButton name={r.name} busy={busy}
            onConfirm={() => void run(() => send('DELETE', `/payment-fee-rules/${r.id}?revision=${r.revision}`, workspace, csrf))} />}</td>
        </tr>)}
          {!list.loading && !list.data?.items.length && <tr><td colSpan={10}><EmptyState title="No payment-fee rules"
            detail="Only actual gateway fees are counted until a rule is added." /></td></tr>}
        </tbody></table></div></section>
  </Gate>;
}

export interface ReturnProfile {
  id: string; store_id: string | null; name: string; return_ship_per_item: MoneyValue; proc_per_package: MoneyValue;
  proc_per_item: MoneyValue; starts_on: string; ends_on: string | null; revision: number;
  surcharges: { country: string; amount: MoneyValue }[];
}
const SURCHARGE_PATTERN = '^\\s*([A-Z]{2} \\d{1,14}(\\.\\d{1,4})?)(\\s*,\\s*[A-Z]{2} \\d{1,14}(\\.\\d{1,4})?)*\\s*$';

/** "DE 150, FR 90" -> [{country, amount}] (validated again server-side). */
export function parseSurcharges(text: string) {
  return text.split(',').map(s => s.trim()).filter(Boolean)
    .map(s => { const [country, amount] = s.split(/\s+/); return { country, amount }; });
}

function ReturnProfiles(props: Props & { stores: StorePolicy[] }) {
  const { workspace, csrf, preview, readOnly, onSessionExpired, stores } = props;
  const list = useApiGet<{ items: ReturnProfile[] }>(preview || !workspace ? null : '/return-cost-profiles',
    workspace, onSessionExpired);
  const { busy, error, run } = useWriter(props, list.retry);
  const empty: Fields = { currency: 'INR' };
  const [f, setF] = useState<Fields>(empty);
  const set = (p: Fields) => setF({ ...f, ...p });
  const storeName = (id: string | null) => (id ? stores.find(s => s.id === id)?.name ?? 'One store' : 'All stores');

  function submit(event: FormEvent) {
    event.preventDefault();
    const body = { name: f.name, store_id: f.store_id || null, currency: f.currency, ...dates(f),
      return_ship_per_item: f.return_ship_per_item || '0', proc_per_package: f.proc_per_package || '0',
      proc_per_item: f.proc_per_item || '0', surcharges: parseSurcharges(f.surcharges ?? '') };
    void run(() => send('POST', '/return-cost-profiles', workspace, csrf, body)).then(ok => { if (ok) setF(empty); });
  }
  const amountField = (key: string, label: string) => <Field label={label}><input inputMode="decimal" pattern={AMOUNT_PATTERN}
    value={f[key] ?? ''} onChange={e => set({ [key]: e.target.value.trim() })} /></Field>;
  const items = list.data?.items ?? [];
  return <>
    {error && <ErrorState message={error} />}
    {!readOnly && <form className="panel batch-form" onSubmit={submit} aria-label="Add return cost profile">
      <h2 className="panel-title">Add return cost profile</h2>
      <Field label="Name" wide><input required maxLength={120} value={f.name ?? ''} onChange={e => set({ name: e.target.value })} /></Field>
      <Field label="Store"><select value={f.store_id ?? ''} onChange={e => set({ store_id: e.target.value })}>
        <option value="">All stores</option>{stores.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></Field>
      {amountField('return_ship_per_item', 'Return shipping per item')}
      {amountField('proc_per_package', 'Processing per package')}
      {amountField('proc_per_item', 'Processing per item')}
      <Field label="Currency"><select value={f.currency} onChange={e => set({ currency: e.target.value })}>
        {CURRENCIES.map(c => <option key={c}>{c}</option>)}</select></Field>
      <Field label="Country surcharges (optional)" wide><input placeholder="DE 150, FR 90" pattern={SURCHARGE_PATTERN}
        value={f.surcharges ?? ''} onChange={e => set({ surcharges: e.target.value.toUpperCase() })} /></Field>
      <DateFields f={f} set={set} />
      <button type="submit" className="primary-button" disabled={busy}><Plus size={16} aria-hidden="true" />Add</button>
      <p className="tiny muted">Charged per physical return (refunds with returned items); the surcharge applies once per
        returned order by its destination country. RTO orders get the return shipping only.</p>
    </form>}
    <section className="panel data-table" aria-label="Return cost profiles">
      <h2 className="panel-title">Return cost profiles</h2>
      <div className="table-scroll"><table><caption className="sr-only">Return cost profiles</caption>
        <thead><tr><th scope="col">Name</th><th scope="col">Store</th><th scope="col" className="numeric">Shipping / item</th>
          <th scope="col" className="numeric">Per package</th><th scope="col" className="numeric">Per item</th>
          <th scope="col">Surcharges</th><th scope="col">Starts</th><th scope="col">Ends</th>
          <th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{items.map(p => <tr key={p.id}>
          <th scope="row">{p.name}</th><td className="tiny">{storeName(p.store_id)}</td>
          <td className="numeric"><MoneyText value={p.return_ship_per_item} /></td>
          <td className="numeric"><MoneyText value={p.proc_per_package} /></td>
          <td className="numeric"><MoneyText value={p.proc_per_item} /></td>
          <td className="tiny">{p.surcharges.length ? p.surcharges.map(s => <span key={s.country} className="block">
            {s.country} <MoneyText value={s.amount} /></span>) : '—'}</td>
          <td>{p.starts_on}</td><td>{p.ends_on ?? 'Open'}</td>
          <td>{!readOnly && <DeleteButton name={p.name} busy={busy}
            onConfirm={() => void run(() => send('DELETE', `/return-cost-profiles/${p.id}?revision=${p.revision}`, workspace, csrf))} />}</td>
        </tr>)}
          {!list.loading && !items.length && <tr><td colSpan={9}><EmptyState title="No return cost profiles"
            detail="Without a profile return costs are left out of the P&L; once one exists, uncovered returns show as unknown." /></td></tr>}
        </tbody></table></div></section>
  </>;
}

export interface InclusionRule {
  id: string; store_id: string | null; rule_type: 'status' | 'channel' | 'tag'; value: string;
  retain_costs: boolean; treat_as_rto: boolean; revision: number;
}
const TYPE_LABELS = { status: 'Order status', channel: 'Sales channel', tag: 'Order tag' };

/* SCR-136 order inclusion rules (CALC-090) and RTO handling (CALC-104). Matching orders leave
   Sales, tax, COGS and the order count; their costs stay unless "keep costs" is off. RTO
   rules always keep costs and add the return leg from the return cost profile. */
export function OrderRules(props: Props) {
  const { workspace, csrf, preview, readOnly, onSessionExpired } = props;
  const list = useApiGet<{ items: InclusionRule[]; observed: Record<'statuses' | 'channels' | 'tags', string[]> }>(
    preview || !workspace ? null : '/order-inclusion-rules', workspace, onSessionExpired);
  const stores = useApiGet<{ stores: { id: string; name: string; active: boolean }[] }>(
    preview || !workspace ? null : '/stores', workspace, onSessionExpired);
  const { busy, error, run } = useWriter(props, list.retry);
  const empty = { rule_type: 'tag' as InclusionRule['rule_type'], value: '', store_id: '', retain_costs: true, treat_as_rto: false };
  const [f, setF] = useState(empty);
  const observed = list.data?.observed;
  const suggestions = f.rule_type === 'status' ? observed?.statuses : f.rule_type === 'channel' ? observed?.channels : observed?.tags;
  const storeName = (id: string | null) => (id ? stores.data?.stores.find(s => s.id === id)?.name ?? 'One store' : 'All stores');

  function submit(event: FormEvent) {
    event.preventDefault();
    void run(() => send('POST', '/order-inclusion-rules', workspace, csrf, { ...f, store_id: f.store_id || null }))
      .then(ok => { if (ok) setF(empty); });
  }
  const items = list.data?.items ?? [];
  return <Gate preview={preview} readOnly={readOnly}>
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {!readOnly && <form className="panel batch-form" onSubmit={submit} aria-label="Add exclusion rule">
      <h2 className="panel-title">Exclude orders</h2>
      <Field label="Match on"><select value={f.rule_type}
        onChange={e => setF({ ...f, rule_type: e.target.value as InclusionRule['rule_type'], value: '' })}>
        {Object.entries(TYPE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
      <Field label="Value" wide><input required maxLength={120} list="observed-values" value={f.value}
        onChange={e => setF({ ...f, value: e.target.value })} />
        <datalist id="observed-values">{(suggestions ?? []).map(v => <option key={v} value={v} />)}</datalist></Field>
      <Field label="Store"><select value={f.store_id} onChange={e => setF({ ...f, store_id: e.target.value })}>
        <option value="">All stores</option>
        {(stores.data?.stores ?? []).filter(s => s.active).map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></Field>
      <label className="tiny inline-check"><input type="checkbox" checked={f.treat_as_rto}
        onChange={e => setF({ ...f, treat_as_rto: e.target.checked, retain_costs: e.target.checked || f.retain_costs })} />
        Returned to origin (RTO)</label>
      <label className="tiny inline-check"><input type="checkbox" checked={f.retain_costs} disabled={f.treat_as_rto}
        onChange={e => setF({ ...f, retain_costs: e.target.checked })} /> Keep shipping, payment and other costs</label>
      <button type="submit" className="primary-button" disabled={busy}><Plus size={16} aria-hidden="true" />Add rule</button>
      <p className="tiny muted">Rules apply to every report at once; orders stay in the ledger and come back when a rule
        is removed. Suggestions list the statuses, channels and tags seen in the last year.</p>
    </form>}
    <section className="panel data-table" aria-label="Exclusion rules">
      <div className="table-scroll"><table><caption className="sr-only">Exclusion rules</caption>
        <thead><tr><th scope="col">Match on</th><th scope="col">Value</th><th scope="col">Store</th>
          <th scope="col">Costs</th><th scope="col">RTO</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{items.map(r => <tr key={r.id}>
          <td>{TYPE_LABELS[r.rule_type]}</td><th scope="row">{r.value}</th><td className="tiny">{storeName(r.store_id)}</td>
          <td><label className="tiny inline-check"><input type="checkbox" checked={r.retain_costs} disabled={readOnly || busy || r.treat_as_rto}
            onChange={e => void run(() => send('PATCH', `/order-inclusion-rules/${r.id}`, workspace, csrf,
              { revision: r.revision, retain_costs: e.target.checked }))} />
            {r.retain_costs ? 'Kept' : 'Dropped'}<span className="sr-only"> for {r.value}</span></label></td>
          <td>{r.treat_as_rto ? 'Yes' : 'No'}</td>
          <td>{!readOnly && <DeleteButton name={r.value} busy={busy}
            onConfirm={() => void run(() => send('DELETE', `/order-inclusion-rules/${r.id}?revision=${r.revision}`, workspace, csrf))} />}</td>
        </tr>)}
          {!list.loading && !items.length && <tr><td colSpan={6}><EmptyState title="Every order is included"
            detail="Add a rule to leave cancelled, test or RTO orders out of sales." /></td></tr>}
        </tbody></table></div></section>
  </Gate>;
}
