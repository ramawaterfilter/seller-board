import type { TargetStatusCode, TargetValue } from '../../../components/molecules/TargetRule';

export interface TargetsProps { workspace: string; preview: boolean; onSessionExpired: () => void; csrf: string; readOnly: boolean }

export interface Cell {
  period_key: string; target: TargetValue; target_id: string | null; revision: number | null; actual: TargetValue;
  variance: TargetValue; variance_pct: string | null; status: TargetStatusCode;
}
export interface Row {
  metric: string; label: string; months: Cell[];
  scope: { type: string; legal_entity_id: string | null; channel_code: string | null };
}
export interface Grid { year: number; label: string; version: string; locked: boolean; currency: string; months: string[]; rows: Row[] }
export interface Problem { row: number; field: string; code: string; message: string }
export interface ImportResult { rows: number; problems: Problem[]; applied: unknown }
