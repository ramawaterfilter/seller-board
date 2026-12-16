import type { Grant } from '../../../../../services/auth';

export type RunStatus = 'planned' | 'running' | 'passed' | 'failed' | 'aborted';
export interface Run { id: string; store_id: string; store_name: string; currency: string; name: string; starts_on: string; ends_on: string;
  settings_profile: 'mirror' | 'as_configured'; status: RunStatus; created_by_email: string;
  signed_off_by_email: string | null; signed_off_at: string | null; revision: number;
  summary: { imports: number; results: number; within: number; out_of_tolerance: number; unexplained: number } }
export interface ImportError { row: number; field: string; code: string; message: string }
export interface ImportRow { id: string | null; file_name: string; export_kind: string; period_from: string; period_to: string; row_count: number;
  status: 'parsed' | 'rejected'; errors: ImportError[]; ignored_columns: string[]; imported_at: string }
export interface RunDetail extends Run { exit_criteria: { met: boolean; months: string[]; checks: { code: string; label: string; passed: boolean; detail: string }[] };
  imports: ImportRow[] }
export interface ImportResponse { import: ImportRow; already_applied: boolean; compared: number }
export interface Result { id: string; grain: string; grain_key: string; metric_code: string; ours: string | null; theirs: string | null;
  diff: string | null; diff_pct: string | null; within_tolerance: boolean; explained_by: string | null; explanation: string | null;
  reviewed_by_email: string | null; reviewed_at: string | null }
export interface Tolerance { metric_code: string; grain: string; abs_tolerance: string; pct_tolerance: string; currency: string | null; source: 'default' | 'workspace' }
export interface StoreOption { id: string; name: string; currency: string; channel: string; active: boolean }

export interface ParallelRunProps {
  workspace: string; csrf: string; grants: Grant[];
  preview: boolean; onSessionExpired: () => void;
}
