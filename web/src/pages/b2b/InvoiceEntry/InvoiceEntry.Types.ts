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
  state_code: string | null; place_of_supply_default: string | null; price_list_id?: string | null;
}
/** The price-list tier the server fills into an empty list price (4-dp decimal strings). */
export interface Quote { price_list_id: string; code: string; name: string; list_price: string; currency: string; min_qty: string }
export interface LineDraft { variant_id: string; hsn: string; qty: string; list_price: string; disc_pct: string; warehouse_id: string; foc: boolean }
