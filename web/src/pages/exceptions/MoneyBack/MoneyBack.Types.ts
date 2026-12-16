import type { MoneyValue } from '../../../services/profit';

export type MoneyBackGroup = 'lost-damaged' | 'returns' | 'fee-changes';

export interface MoneyBackProps {
  workspace: string;
  csrf: string;
  preview: boolean;
  readOnly: boolean;
  onSessionExpired: () => void;
  group: MoneyBackGroup;
}

export interface Candidate { id: string; candidate_type: string; counterparty: string | null; claimable: boolean; sku: string | null;
  title: string | null; order_external_id: string | null; reference: string | null; event_day: string;
  eligibility_deadline: string | null; days_left: number | null; qty: number | null; unit_cost: MoneyValue | null;
  estimated_amount: MoneyValue | null; status: string; revision: number; store: string | null; warehouse: string | null }
export interface CandidateList { as_of: string; items: Candidate[]; claimable_totals: MoneyValue[] }
