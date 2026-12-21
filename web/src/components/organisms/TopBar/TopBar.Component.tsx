/* Layer: organisms > TopBar. Purpose: workspace-wide filters (entity, reporting data) from the URL
   report filter, screen search (Ctrl K), data mode, workspace switch, theme, access and sign out. */
import { Building2, LogOut, MessageSquare, Search, UserRound } from 'lucide-react';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { Button } from '../../atoms/Button';
import { IconButton } from '../../atoms/IconButton';
import { Select } from '../../atoms/Select';
import { channelLabel } from '../../../utils/channel';
import type { TopBarProps } from './TopBar.Types';

const FIELD = 'flex min-w-35 flex-1 items-center gap-2 text-xs text-muted sm:flex-none';

export function TopBar({ directory, workspaceName, preview, theme, onSearch, onSwitchWorkspace, onMyAccess,
  onLogout, signingOut, feedbackHref }: TopBarProps) {
  const { filter, setFilter } = useReportFilter();
  const entityStores = directory.stores.filter(s => filter.entity === 'consolidated' || s.legal_entity_id === filter.entity);
  const channels = [...new Set([...entityStores.map(s => s.channel), 'b2b'])];
  return <header className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-surface px-4 py-2 lg:px-7">
    <div className="flex w-full flex-wrap items-center gap-4 sm:w-auto">
      <label className={FIELD}><span>Entity</span>
        <Select className="min-w-0" value={filter.entity} onChange={e => setFilter({ entity: e.target.value, store: '' })}>
          <option value="consolidated">Consolidated</option>
          {directory.entities.map(e => <option key={e.id} value={e.id}>{e.name}{e.country ? ` · ${e.country}` : ''}</option>)}
        </Select></label>
      <label className={FIELD}><span className="whitespace-nowrap">Reporting data</span>
        <Select className="min-w-0" value={filter.channel} onChange={e => setFilter({ channel: e.target.value, store: '' })}>
          <option value="">All</option>
          {channels.map(c => <option key={c} value={c}>{channelLabel(c)}</option>)}
        </Select></label>
    </div>
    <div className="flex min-w-0 flex-wrap items-center gap-1">
      <Button variant="secondary" aria-label="Search screens" onClick={onSearch}
        icon={<Search size={16} aria-hidden="true" />}>
        <span className="hidden md:inline">Search screens</span>
        <kbd className="hidden rounded-sm border border-line px-1 font-code text-xs sm:inline">Ctrl K</kbd></Button>
      <span className="hidden items-center gap-2 px-2 text-xs text-muted md:inline-flex">
        <span aria-hidden="true" className="size-2 rounded-pill bg-success" />
        {preview ? 'Preview' : directory.demo ? 'Demo · read only' : 'Local data'}</span>
      {!preview && <Button variant="ghost" onClick={onSwitchWorkspace}
        icon={<Building2 size={16} aria-hidden="true" />}>{/* phones: icon only (name stays for screen readers) so the icon row fits 375 px */}
        <span className="sr-only sm:not-sr-only sm:max-w-40 sm:truncate">{workspaceName}</span></Button>}
      {theme}
      {feedbackHref && <IconButton label="Send feedback" icon={<MessageSquare size={18} />}
        onClick={() => window.location.assign(feedbackHref)} />}
      <IconButton label="My access" icon={<UserRound size={18} />} onClick={onMyAccess} />
      <IconButton label={preview ? 'Exit preview' : 'Sign out'} icon={<LogOut size={18} />} onClick={onLogout}
        disabled={signingOut} />
    </div>
  </header>;
}
