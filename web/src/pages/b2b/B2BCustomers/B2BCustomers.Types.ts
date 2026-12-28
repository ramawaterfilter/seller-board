export interface CustomersProps {
  workspace: string; preview: boolean; onSessionExpired: () => void; csrf: string;
  canWrite: boolean; canApprove: boolean;
}
export interface Lookups {
  /** CC-002: tax_regime picks GST or VAT fields; b2b_currency is the entity's base currency for VAT entities. */
  entities: { id: string; name: string; b2b_store_id: string | null; tax_regime: string; b2b_currency: string | null }[];
  states: { code: string; name: string }[];
  territories: { id: string; legal_entity_id: string; code: string; name: string }[];
  salespeople: { id: string; legal_entity_id: string; code: string; display_name: string }[];
  variants: { id: string; sku: string; title: string }[];
}
/** One quantity tier of a price list (F-M01): ex-GST list price as a 4-dp string plus currency. */
export interface PriceItem {
  variant_id: string; sku: string; min_qty: string; list_price: string; currency: string; max_disc_pct: string | null;
  valid_from: string; valid_to: string | null;
}
export interface PriceList {
  id: string; legal_entity_id: string; entity: string; code: string; name: string; currency: string; valid_from: string;
  valid_to: string | null; revision: number; customers: number; items: PriceItem[];
}
export interface Customer {
  id: string; legal_entity_id: string; entity: string; customer_code: string; legal_name: string; customer_type: string;
  gst_registration_type: string; gstin: string | null; state_code: string | null; place_of_supply_default: string | null;
  vat_number: string | null; currency: string;
  credit_terms_days: number; credit_limit: string | null; territory: string | null; salesperson: string | null;
  posted_invoices: number; billed_net: string; last_invoice: string | null; status: string; revision: number;
  price_list_id: string | null; price_list: string | null;
}
