import type { Grant } from '../../../services/auth';

export interface DiagnosticsProps { workspace: string; csrf: string; grants: Grant[]; preview: boolean; onSessionExpired: () => void }

export interface Job { id: string; connector_id: string; connector_name: string; store_id: string | null; store_name: string | null;
  job_type: string; state: string; queued_at: string | null; started_at: string | null; finished_at: string | null;
  duration_seconds: number | string | null; records: number | null; error_code: string | null }
export type Status = 'FRESH' | 'STALE' | 'MISSING';
export interface Source { source: string; last: string | null; age_hours: string | null; status: Status }
export interface Freshness { as_of: string; max_age_hours: number;
  stores: { store_id: string; store_name: string; channel: string; timezone: string; sources: Source[] }[]; workspace: Source[] }
