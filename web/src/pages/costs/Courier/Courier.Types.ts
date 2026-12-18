import type { MoneyValue } from '../../../services/profit';

export interface Charge {
  id: string; invoice_no: string; invoice_date: string; awb: string | null; order_ref: string | null;
  forward_charge: MoneyValue; return_charge: MoneyValue; cod_charge: MoneyValue; rto_charge: MoneyValue;
  other_charge: MoneyValue; shipment_status: string; match_status: string; matched_order: string | null;
  revision: number;
}

export interface ImportResult {
  rows: number; duplicates: number; by_status: Record<string, number>; dropped_columns: string[];
  invoices: { invoice_no: string; footing_status: string; variance: string | null; currency: string }[];
}

export interface Queue {
  items: Charge[]; summary: Record<string, number>;
  held_invoices: { invoice_no: string; provider_code: string; invoice_date: string; variance: MoneyValue }[];
}

export interface CourierActualsProps {
  workspace: string; csrf: string; preview: boolean; readOnly: boolean; onSessionExpired: () => void;
  stores: { id: string; name: string }[];
  /** Runs after a successful import (missing data dialog refresh). */
  onImported?: () => void;
}
