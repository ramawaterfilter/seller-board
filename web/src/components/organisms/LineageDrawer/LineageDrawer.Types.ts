import type { ScreenId } from '../../../routes';
import type { MoneyValue } from '../../../services/profit';
import type { ReportFilter } from '../../../utils/reportFilter';

export type Basis = 'compat' | 'cm';

export interface LineageInput {
  metric: string; label: string; value: MoneyValue | null; count?: number | null; calc_id: string | null; flags: string[]; estimated: boolean;
}

/** GET /api/v1/explain/{metric} (SCR-129). */
export interface Explain {
  metric: string; label: string; basis: Basis; kind: 'money' | 'ratio' | 'count'; value: MoneyValue | null;
  ratio: string | null; count: number | null; currency: string; from: string; to: string;
  calc: { id: string; name: string; formula: string; golden_vectors: string[] } | null; note: string;
  inputs: LineageInput[]; flags: string[]; status: string;
  reconciliation: { np_compat: MoneyValue | null; np_cm: MoneyValue | null; equal: boolean | null };
  sources: {
    orders: number; order_lines: number; refunds: number; fee_events: number; ad_spend_days: number; b2b_lines: number;
    sample: { kind: string; ref: string; day: string }[];
  };
  fx_rate_ids: number[]; data_as_of: string | null;
}

/** Session context the Shell provides so a LineageButton needs only {metric, label, basis}. */
export interface LineageSession {
  workspace: string; preview: boolean; onSessionExpired: () => void; go?: (screen: ScreenId) => void;
}

export interface LineageDrawerProps {
  metric: string; label: string; basis?: Basis; filter: ReportFilter; onClose: () => void;
}

export interface LineageButtonProps {
  metric: string; label: string; basis?: Basis;
  /** Explain a specific period (e.g. a tile) instead of the current filter's period. */
  period?: string;
}
