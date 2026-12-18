import type { Grant } from '../../../services/auth';
import type { LinkedConnection } from './Parts/ShopifyReporting';

export type { Store } from './Parts/ShopifyReporting';

export interface ChannelsProps {
  workspace: string; csrf: string; grants: Grant[]; preview: boolean; onSessionExpired: () => void;
}

export interface Connection extends LinkedConnection {
  shop_domain: string; auth_mode: 'client_credentials' | 'offline_token';
  status: string; shop_name: string | null; currency: string | null;
  scopes: string[]; last_success_at: string | null; last_error: string | null;
  /** CON-06 Shopify Payments fee sync status of the last sync. */
  payment_fees?: 'synced' | 'scope_missing' | 'not_activated' | null;
  sync_runner?: 'inline' | 'worker'; next_sync_at?: string | null;
  sync_interval_hours?: number;  // ponytail: not in the API yet; the "every N hours" part shows only when it is sent
}

export interface Job {
  id: string; state: string; queued_at: string; produced_raw_count: number; error_code: string | null; attempt?: number; next_retry_at?: string | null;
  params: { stream?: string }; trigger?: 'manual' | 'schedule' | null;
}

export type ConnectionAction = 'check' | 'sync' | 'paused' | 'disconnected' | 'pending_auth';
