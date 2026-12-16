export interface SuppliersProps {
  workspace: string;
  csrf: string;
  preview: boolean;
  readOnly: boolean;
  onSessionExpired: () => void;
}

export interface Supplier { id: string; name: string; currency: string; mfg_days: number; ship_days: number;
  payment_terms: string | null; notes: string | null; revision: number; open_orders: number }
