import type { MoneyValue } from '../../../services/profit';

export interface CashflowProps { workspace: string; preview: boolean; onSessionExpired: () => void; csrf: string; readOnly: boolean }

export interface CashRow { month: string; complete: boolean; opening: MoneyValue | null; payouts: MoneyValue | null; investments: MoneyValue | null;
  expenses: MoneyValue | null; goods: MoneyValue | null; dividends: MoneyValue | null; net: MoneyValue | null; closing: MoneyValue | null }

export interface CashEntry { id: string; day: string; kind: string; amount: MoneyValue; note: string | null; revision: number }

export interface CashflowData { currency: string; from: string; to: string; fx_missing: boolean; rows: CashRow[]; forecast_next_net: MoneyValue | null;
  forecast_closing: MoneyValue | null; entries: CashEntry[] }
