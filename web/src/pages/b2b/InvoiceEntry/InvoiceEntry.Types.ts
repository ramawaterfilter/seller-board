export interface InvoiceEntryProps {
  workspace: string; preview: boolean; onSessionExpired: () => void; csrf: string;
  canWrite: boolean; canApprove: boolean;
  onSaved: (id: string) => void;
}
export interface Lookups {
  states: { code: string; name: string }[];
  warehouses: { id: string; code: string; name: string }[];
  variants: { id: string; sku: string; title: string }[];
}
export interface CustomerOption {
  id: string; customer_code: string; legal_name: string; status: string;
  state_code: string | null; place_of_supply_default: string | null;
}
export interface LineDraft { variant_id: string; hsn: string; qty: string; list_price: string; disc_pct: string; warehouse_id: string; foc: boolean }
