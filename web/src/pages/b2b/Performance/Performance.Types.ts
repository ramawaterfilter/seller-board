export interface PerformanceProps {
  workspace: string; preview: boolean; onSessionExpired: () => void; csrf: string;
  canWrite: boolean; canApprove: boolean;
}
export interface PerfRow {
  key: string | null; label: string; currency: string; invoices: number; net_sales: string; cogs: string | null; free_goods: string | null;
  freight_borne: string; schemes: string; commission: string | null; commission_basis: string | null; collected: string; bank_charges: string;
  contribution: string | null; margin: string | null; realisation: string | null;
}
export interface Rule { id: string; salesperson: string | null; basis: string; rate: string; valid_from: string }
export interface PerfData { from: string; to: string; currency: string | null; items: PerfRow[]; rules: Rule[] }
export interface Lookups {
  entities: { id: string; b2b_store_id: string | null }[];
  salespeople: { id: string; display_name: string }[];
}
