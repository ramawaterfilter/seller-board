import type { MoneyValue } from '../../../services/profit';

export interface AdSpendProps { workspace: string; csrf: string; preview: boolean; readOnly: boolean; onSessionExpired: () => void }

export interface AdAccount {
  id: string; name: string; platform: string; store_id: string; store_name: string; currency: string;
  status: 'active' | 'paused' | 'revoked'; revision: number;
}

/** One entered month of a manual account; `estimate` = manual (csv_upload) spend, labelled "est.". */
export interface SpendMonth {
  account_id: string; account_name: string; store_id: string; month: string; total: MoneyValue;
  days: number; source: 'estimate' | 'api'; estimate: boolean; api_days: boolean;
}

export interface MonthResult { month: string; total: MoneyValue; written_days: number; unchanged_days: number; superseded_days: number }

export interface ImportProblem { row: number; field: string; code: string; message: string }
export interface ImportResult {
  rows: number; valid_rows: number; errors: ImportProblem[];
  written_days?: number; unchanged_days?: number; superseded_days?: number;
}

export interface StoreRow { id: string; name: string; market: string; active: boolean }
