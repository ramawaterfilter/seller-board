import type { MoneyValue } from '../../../services/profit';

export interface Expense {
  id: string; store_id: string | null; kind: 'indirect' | 'variable'; name: string; category: string | null;
  amount: MoneyValue | null; frequency: string | null; calc_basis: string | null; rate: string | null;
  show_under_advertising: boolean; starts_on: string; ends_on: string | null; revision: number;
}

export interface StoreRow { id: string; name: string; market: string; active: boolean }

export interface Draft {
  name: string; category: string; store_id: string; amount: string; currency: string; frequency: string;
  calc_basis: string; rate_pct: string; show_under_advertising: boolean; starts_on: string; ends_on: string;
}

export interface ExpensesProps {
  kind: Expense['kind']; workspace: string; csrf: string; preview: boolean; readOnly: boolean; onSessionExpired: () => void;
}
