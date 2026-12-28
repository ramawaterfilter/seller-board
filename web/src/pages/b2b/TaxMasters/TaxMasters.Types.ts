export interface TaxMastersProps {
  workspace: string; preview: boolean; onSessionExpired: () => void; csrf: string;
  canWrite: boolean; canApprove: boolean; canTaxWrite: boolean; canTaxApprove: boolean;
}
export interface Rate {
  id: string; hsn_code: string; description: string | null; gst_rate: string; effective_from: string; effective_to: string | null;
  source_note: string; maker_id: string; checker_id: string | null; maker: string; checker: string | null; revision: number;
}
export interface EntitySettings {
  legal_entity_id: string; name: string; country: string; state_code: string | null; gstin: string | null; aato_cr: string | null;
  udyam_registered: boolean | null; ewb_threshold: string; tds_194q_rate: string; tds_threshold: string; msme_payment_days: number;
  export_realisation_months: number; revision: number | null;
  /** CC-002: the regime decides which settings and documents apply (GST_SELLER default). */
  tax_regime: 'VAT_SELLER' | 'GST_SELLER' | 'CONSUMPTION_TAX' | 'SALES_TAX_MF' | 'MF_VAT'; vat_number: string | null;
}
export interface VatRate {
  id: string; legal_entity_id: string; entity: string; code: string; description: string | null; rate: string; effective_from: string;
  effective_to: string | null; source_note: string; maker_id: string; checker_id: string | null; maker: string; checker: string | null; revision: number;
}
export interface Lut { id: string; entity: string; fy: string; lut_ref: string; valid_from: string; valid_to: string }
export interface Series { id: string; entity: string; fy: string; doc_type: string; prefix: string; pad_width: number; next_no: number; numbering_mode: string }
export interface Masters { user_id: string; rates: Rate[]; vat_rates: VatRate[]; settings: EntitySettings[]; luts: Lut[]; series: Series[] }
export interface Flag { invoice_id: string; doc_no: string; doc_date: string; customer: string; flags: string[]; aato_unknown: boolean }
export type Run = (action: () => Promise<unknown>) => Promise<boolean>;
