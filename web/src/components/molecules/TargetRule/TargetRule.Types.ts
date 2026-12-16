import type { MoneyValue } from '../../../services/profit';

export type TargetValue = MoneyValue | { count: number } | null;
export type TargetStatusCode = 'on_track' | 'at_risk' | 'off_track' | null;

/** One metric's month-to-date target progress (GET /targets/progress, SCR-131). */
export interface ProgressItem { metric: string; target: TargetValue; actual: TargetValue; progress: string | null; status: TargetStatusCode }

export interface TargetStatusProps { status: TargetStatusCode }

export interface TargetRuleProps {
  item: ProgressItem | undefined;
  /** Metric name for the progress bar's accessible name ("Sales target progress"). */
  label: string;
}
