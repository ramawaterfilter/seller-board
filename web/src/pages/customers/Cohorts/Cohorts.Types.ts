import type { MoneyValue } from '../../../services/profit';

export interface CohortsProps {
  workspace: string;
  preview: boolean;
  onSessionExpired: () => void;
}

export interface Cohort { cohort: string; new_buyers: number; acquisition_spend: MoneyValue | null; cac: MoneyValue | null;
  repeat_rate: string | null; median_days_to_second: string | null; payback_month: number | null;
  payback_flag: string | null; cells: (string | MoneyValue | null)[] }
export interface CohortData { currency: string; from: string; to: string; as_of: string; metric: string; cohorts: Cohort[] }
