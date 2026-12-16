export interface CustomersProps {
  workspace: string; preview: boolean; onSessionExpired: () => void; csrf: string;
  canWrite: boolean; canApprove: boolean;
}
export interface Lookups {
  entities: { id: string; name: string; b2b_store_id: string | null }[];
  states: { code: string; name: string }[];
  territories: { id: string; legal_entity_id: string; code: string; name: string }[];
  salespeople: { id: string; legal_entity_id: string; code: string; display_name: string }[];
}
export interface Customer {
  id: string; legal_entity_id: string; entity: string; customer_code: string; legal_name: string; customer_type: string;
  gst_registration_type: string; gstin: string | null; state_code: string | null; place_of_supply_default: string | null;
  credit_terms_days: number; credit_limit: string | null; territory: string | null; salesperson: string | null;
  posted_invoices: number; billed_net: string; last_invoice: string | null; status: string; revision: number;
}
