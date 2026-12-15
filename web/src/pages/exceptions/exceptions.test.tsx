import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_FILTER, FilterContext } from '../../shell/filters';
import { AlertRouting, Alerts, Claims, MoneyBack } from './Exceptions';

const inr = (amount: string) => ({ amount, currency: 'INR' });
const ALERTS = { timezone: 'Asia/Kolkata', open_by_category: { system: { major: 1, minor: 0 }, inventory: { major: 0, minor: 2 } },
  items: [{ id: 'a1', rule_type: 'SOURCE_STALE', label: 'A store or stock source stopped updating', category: 'system',
    priority: 'major', description: 'Shopify UK (SYNTH): no new orders since 2026-10-20 10:00 UTC', comment: null,
    raised_at: '2026-12-15T06:00:00+00:00', resolved_at: null, revision: 1, store: 'Shopify UK (SYNTH)', sku: null,
    escalated: true, delivered: { in_app: '2026-12-15T06:00:00+00:00', email: 'not_configured' } }] };
const RULES = { email_configured: false, users: [{ id: 'u1', display_name: 'SYNTH Finance' }], items: [
  { rule_type: 'AD_SPEND_SPIKE', label: "Yesterday's spend is far above usual", category: 'advertising', priority: 'minor',
    params: { multiple: '2' }, dedup_ttl_hours: 24, escalate_after_hours: 24, channels: ['in_app'], recipients: [], enabled: true, revision: null }] };
const CANDIDATES = { as_of: '2026-10-21', claimable_totals: [inr('2499.0000')], items: [
  { id: 'c1', candidate_type: 'refund_without_return', counterparty: 'Customer return / carrier', claimable: true, sku: 'SKU-GF-17L',
    title: 'Gravity Filter · 17 L', order_external_id: 'SYNTH-IN-1', reference: null, event_day: '2026-08-01',
    eligibility_deadline: '2026-11-14', days_left: 24, qty: 1, unit_cost: null, estimated_amount: inr('2499.0000'),
    status: 'open', revision: 3, store: 'Shopify India (SYNTH)', warehouse: null },
  { id: 'c2', candidate_type: 'damaged', counterparty: 'Rama Factory (SYNTH)', claimable: false, sku: 'SKU-CANDLE-2',
    title: 'Ceramic Candle', order_external_id: null, reference: 'SKU-CANDLE-2', event_day: '2026-10-21',
    eligibility_deadline: '2026-12-20', days_left: 60, qty: 2, unit_cost: inr('560.0000'), estimated_amount: inr('1120.0000'),
    status: 'open', revision: 1, store: null, warehouse: 'WH-IN-FACTORY' }] };
const CLAIMS = { totals: [{ claimed: inr('2499.0000'), realized: inr('999.6000'), rate: '0.4000' }], items: [
  { id: 'k1', candidate_type: 'refund_without_return', counterparty: 'Customer return / carrier', sku: 'SKU-GF-17L', reference: null,
    order_external_id: 'SYNTH-IN-1', case_reference: 'SYNTH-CASE-1', policy_version: 'SYNTH v1', deadline: '2026-11-14',
    filed_on: '2026-10-21', status: 'partial', revision: 2, claimed_amount: inr('2499.0000'), realized: inr('999.6000'),
    open: inr('1499.4000'), realization_rate: '0.4000', reimbursement_gap: null, age_days: 0, credits: [] }] };
const routes: [string, unknown][] = [['/alerts/run', { raised: 1, cleared: 0 }], ['/alerts?', ALERTS], ['/alert-rules', RULES],
  ['/moneyback/candidates', CANDIDATES], ['/moneyback/claims', CLAIMS]];
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const hit = routes.find(([p]) => String(url).includes(p));
  if (init?.method && init.method !== 'GET' && !String(url).includes('/alerts/run')) return new Response('{}', { status: 200 });
  return new Response(JSON.stringify(hit ? hit[1] : {}), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const withFilter = (node: React.ReactNode) => render(<FilterContext.Provider
  value={{ filter: DEFAULT_FILTER, setFilter: () => undefined }}>{node}</FilterContext.Provider>);
const props = { workspace: 'ws-1', preview: false, onSessionExpired: () => undefined, csrf: 'c', readOnly: false };
const writes = () => fetchMock.mock.calls.filter(([, i]) => i?.method && i.method !== 'GET');

describe('REQ-069 / REQ-070 Alerts (SCR-076)', () => {
  it('runs checks on open, shows escalation and delivery, and resolves', async () => {
    const { container } = withFilter(<Alerts {...props} />);
    await screen.findByRole('rowheader', { name: /no new orders since/ });
    await waitFor(() => expect(writes()[0][0]).toContain('/alerts/run'));
    expect(screen.getByText('Escalated')).toBeDefined();
    expect(screen.getByText(/E-mail: not configured/)).toBeDefined();
    fireEvent.click(screen.getByRole('button', { name: /Resolve: Shopify UK/ }));
    await waitFor(() => expect(writes().some(([u]) => String(u).includes('/alerts/a1/resolve'))).toBe(true));
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });

  it('is read only without alerts.manage and never runs checks', async () => {
    withFilter(<Alerts {...props} readOnly />);
    await screen.findByRole('rowheader', { name: /no new orders since/ });
    expect(writes()).toHaveLength(0);
    expect(screen.queryByRole('button', { name: 'Run checks' })).toBeNull();
  });
});

describe('REQ-070 Alert routing (SCR-077)', () => {
  it('turns on e-mail for a rule with its revision', async () => {
    const { container } = withFilter(<AlertRouting {...props} />);
    fireEvent.click(await screen.findByRole('checkbox', { name: /E-mail for Yesterday/ }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0][0]).toContain('/alert-rules/AD_SPEND_SPIKE');
    expect(JSON.parse(String(writes()[0][1]?.body))).toEqual({ revision: null, channels: ['in_app', 'email'] });
    expect(screen.getByText(/E-mail delivery is not configured/)).toBeDefined();
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});

describe('REQ-065 / REQ-067 Money Back (SCR-071, SCR-073)', () => {
  it('files a claim with the estimate and keeps internal write-offs unclaimable', async () => {
    const { container } = withFilter(<MoneyBack {...props} group="returns" />);
    await screen.findByText('24 days left');
    expect(screen.getByText('Internal write-off')).toBeDefined();
    expect(screen.queryByRole('button', { name: 'Claim SKU-CANDLE-2' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Claim SYNTH-IN-1' }));
    const form = screen.getByRole('form', { name: /File claim for SYNTH-IN-1/ });
    fireEvent.change(within(form).getByLabelText('Case reference'), { target: { value: 'SYNTH-CASE-9' } });
    fireEvent.submit(form);
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0][0]).toContain('/moneyback/candidates/c1/claims');
    expect(JSON.parse(String(writes()[0][1]?.body))).toEqual({ revision: 3, claimed_amount: '2499.0000',
      case_reference: 'SYNTH-CASE-9', policy_version: null, evidence_note: null });
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });

  it('records a credit on a claim', async () => {
    const { container } = withFilter(<Claims {...props} />);
    await screen.findByRole('rowheader', { name: /SYNTH-CASE-1/ });
    fireEvent.change(screen.getByLabelText('Credit amount for SYNTH-CASE-1'), { target: { value: '1499.4' } });
    fireEvent.change(screen.getByLabelText('Credit date for SYNTH-CASE-1'), { target: { value: '2026-11-02' } });
    fireEvent.click(screen.getByRole('button', { name: 'Record credit for SYNTH-CASE-1' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(JSON.parse(String(writes()[0][1]?.body))).toEqual({ revision: 2, amount: '1499.4', received_on: '2026-11-02' });
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});
