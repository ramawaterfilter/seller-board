import type { Grant } from '../../../services/auth';
import type { TabStore } from './Parts/AccountTabs';

export interface AccountSettingsProps {
  workspace: string; csrf: string; grants: Grant[]; preview: boolean; onSessionExpired: () => void;
}

export interface WorkspaceSettings {
  id: string;
  name: string;
  reporting_currency: string;
  fx_policy: 'order' | 'posted' | 'settlement';
  timezone: string;
  period_start_day: number;
  fiscal_year_start_month: number;
  demo_mode: boolean;
  retention_months?: number | null;
  revision: number;
}
export interface DirectoryStore extends TabStore {
  id: string;
  name: string;
  channel: string;
  market: string;
  currency: string;
  timezone: string;
  period_start_day: number;
  active: boolean;
  legal_entity_id: string | null;
  brand_id: string | null;
  revision: number;
}
export interface DirectoryEntry {
  id: string;
  name: string;
  country?: string;
  active: boolean;
  revision: number;
}
export type EntryKind = 'legal-entities' | 'brands';
