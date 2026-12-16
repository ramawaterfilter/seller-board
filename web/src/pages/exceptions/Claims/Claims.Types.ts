import type { MoneyValue } from '../../../services/profit';

export interface ClaimsProps {
  workspace: string;
  csrf: string;
  preview: boolean;
  readOnly: boolean;
  onSessionExpired: () => void;
}

export interface Claim { id: string; candidate_type: string; counterparty: string | null; sku: string | null; reference: string | null;
  order_external_id: string | null; case_reference: string | null; policy_version: string | null; deadline: string | null;
  filed_on: string; status: string; revision: number; claimed_amount: MoneyValue; realized: MoneyValue; open: MoneyValue;
  realization_rate: string | null; reimbursement_gap: MoneyValue | null; age_days: number;
  credits: { id: string; amount: MoneyValue; received_on: string; reference: string | null }[] }
export interface ClaimList { items: Claim[]; totals: { claimed: MoneyValue; realized: MoneyValue; rate: string | null }[] }
