import { Checkbox, Select, Text } from '../../../components/atoms';
import { Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { send } from '../../../services/http';
import { useRunner } from '../../../hooks/useRunner';
import { useApiGet } from '../../../hooks/useApiGet';
import type { AlertRoutingProps, Rule, RuleList } from './AlertRouting.Types';

/* Alert routing (WP-17, SCR-077): per-rule switch, priority, e-mail channel and recipients, saved
   with the rule's revision. Ad rules are spend-only (AD_SPEND_MISSING, AD_SPEND_SPIKE). */
const CATEGORY_LABELS: Record<string, string> = { inventory: 'Inventory', financial: 'Financial', advertising: 'Ad spend',
  system: 'Data sources', product: 'Product', performance: 'Performance' };

export function AlertRouting({ workspace, preview, onSessionExpired, csrf, readOnly }: AlertRoutingProps) {
  const list = useApiGet<RuleList>(preview || !workspace ? null : '/alert-rules', workspace, onSessionExpired);
  const { busy, error, run } = useRunner(onSessionExpired, list.retry);
  if (preview) return <Panel title="Alert rules"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load exceptions" /></Panel>;
  const data = list.data;
  const patch = (r: Rule, body: Record<string, unknown>) => void run(() =>
    send('PATCH', `/alert-rules/${r.rule_type}`, workspace, csrf, { revision: r.revision, ...body }));
  const columns: DataColumn<Rule>[] = [
    { key: 'rule', header: 'Rule', rowHeader: true, cell: r => <>{r.label}
      <Text block tone="muted" size="xs">{CATEGORY_LABELS[r.category] ?? r.category}</Text>
      {Object.keys(r.params).length > 0 && <Text block size="xs">
        {Object.entries(r.params).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`).join(' · ')}</Text>}</> },
    { key: 'on', header: 'On', cell: r => <Checkbox label={<span className="sr-only">Enable {r.label}</span>} checked={r.enabled}
      disabled={readOnly || busy} onChange={e => patch(r, { enabled: e.target.checked })} /> },
    { key: 'priority', header: 'Priority', cell: r => <Select aria-label={`Priority for ${r.label}`} value={r.priority}
      disabled={readOnly || busy} onChange={e => patch(r, { priority: e.target.value })}>
      <option value="major">Major</option><option value="minor">Minor</option></Select> },
    { key: 'dedup', header: 'Repeat window', align: 'right', cell: r => <>{r.dedup_ttl_hours} h
      <Text block tone="muted" size="xs">Escalates after {r.escalate_after_hours} h</Text></> },
    { key: 'email', header: 'E-mail', cell: r => <Checkbox label={<span className="sr-only">E-mail for {r.label}</span>}
      checked={r.channels.includes('email')} disabled={readOnly || busy}
      onChange={e => patch(r, { channels: e.target.checked ? ['in_app', 'email'] : ['in_app'] })} /> },
    { key: 'recipients', header: 'Recipients', cell: r => <Select aria-label={`Recipients for ${r.label}`} multiple value={r.recipients}
      disabled={readOnly || busy} onChange={e => patch(r, { recipients: [...e.target.selectedOptions].map(o => o.value) })}>
      {(data?.users ?? []).map(u => <option key={u.id} value={u.id}>{u.display_name}</option>)}</Select> },
  ];
  return <div className="flex flex-col gap-4">
    {readOnly && <Notice tone="warning">Read only: this workspace is a demo or your role cannot change alerts or claims</Notice>}
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {data && !data.email_configured && <Notice>E-mail delivery is not configured: e-mail routing is saved and shown as
      “not configured” on each alert until a sender is set up</Notice>}
    <Panel title="Alert rules" flush>
      <DataTable caption="Alert rules and routing" columns={columns} rows={data?.items ?? []} rowKey={r => r.rule_type}
        loading={list.loading && !data} empty={{ title: 'No alert rules' }} />
    </Panel>
  </div>;
}
