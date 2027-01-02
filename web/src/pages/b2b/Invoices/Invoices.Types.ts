export interface InvoicesProps {
  workspace: string; preview: boolean; onSessionExpired: () => void; csrf: string;
  canWrite: boolean; canApprove: boolean;
  /** Invoice id to open on arrival (from ?invoice=). */
  focus?: string;
}
export interface Series { legal_entity_id: string; doc_type: string; numbering_mode: 'external' | 'internal' }
export interface Row {
  id: string; doc_no: string | null; doc_date: string; status: string; supply_type: string; place_of_supply: string | null;
  taxable_total: string; cgst_total: string; sgst_total: string; igst_total: string; vat_total: string; grand_total: string; currency: string;
  dedup_status: string; external_ref: string | null; revision: number; source: string; customer: string;
  customer_code: string; maker: string | null; checker: string | null; maker_id: string | null; entity: string;
  /** Typed by the maker when a line discount is above the price list's max_disc_pct (owner decision 2026-12-17). */
  discount_reason?: string | null;
}
export interface Note {
  id: string; doc_no: string | null; doc_date: string; status: string; reason: string; grand_total: string; taxable_total: string;
  vat_total: string; currency: string; revision: number; maker_id: string; linked_invoice_id: string; invoice_no: string | null; customer: string; gst_deadline: string | null;
  legal_entity_id: string;
}
export interface Line {
  id: string; line_no: number; sku: string; hsn: string | null; tax_code: string | null; qty: string; list_price: string; disc_pct: string;
  /** gst_rate holds the line's rate under both regimes (the VAT rate on a 'vat' document). */
  taxable: string; gst_rate: string; cgst: string; sgst: string; igst: string; vat: string; currency: string; warehouse: string; foc: boolean;
  credited_qty: string; credited_taxable: string;
}
export interface Detail extends Row {
  legal_entity_id: string; fy: string; irn: string | null; ewb_no: string | null; rate_missing: boolean; freight_taxable: string;
  lines: Line[];
  credit_notes: Note[];
  dedup_checks: { candidate_source: string; rule: string; outcome: string }[];
}
export type Run = (action: () => Promise<unknown>) => Promise<boolean>;
export type Post = (path: string, revision: number, entity: string, docType: string) => Promise<void>;
