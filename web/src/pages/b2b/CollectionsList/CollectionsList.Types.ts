export interface CollectionsProps {
  workspace: string; preview: boolean; onSessionExpired: () => void; csrf: string;
  canWrite: boolean; canApprove: boolean;
}
export const BUCKETS = ['0-30', '31-45', '46-60', '61-90', '>90'] as const;
export type Bucket = typeof BUCKETS[number];
export interface Inv {
  id: string; doc_no: string; doc_date: string; due_date: string; currency: string; grand_total: string; paid: string; tds: string;
  charges: string; credited: string; customer: string; customer_id: string; outstanding: string;
  /** CC-002: the entity base currency (INR for GST entities, the store currency for a VAT entity). outstanding_inr is a legacy alias. */
  base_currency: string; outstanding_base: string; outstanding_inr: string; age_days: number;
  bucket: Bucket; days_overdue: number; msme_flag: boolean | null; expected_tds: string; fx_gain: string; realisation_due_date: string | null;
  realisation_overdue: boolean;
}
export interface Cust {
  customer_id: string; customer: string; customer_code: string; base_currency: string; outstanding: string; overdue: string; dso: string | null;
  ecl: string; credit_limit: string | null; available_credit: string | null; msme_overdue: number; buckets: Record<Bucket, string>;
}
export interface Receipt {
  id: string; receipt_date: string; mode: string; bank_ref: string | null; amount_received: string; currency: string;
  fx_rate: string; tds_withheld: string; bank_charges: string; reversal_of: string | null; reason: string | null; customer: string;
  reversed: boolean; allocated: string;
  /** F-M05: EXPECTED until the customer's certificate for the receipt's FY quarter is recorded (or, before
      2026-12-17, a per-receipt Form 16A / 26AS reference); MISMATCH when that certificate's amount differs;
      null without TDS or when reversed. */
  tds_status: TdsStatus | null; tds_form: string | null; certificate_ref: string | null; certificate_date: string | null;
  tds_fy: string; tds_quarter: number; quarter_certificate_no: string | null;
}
export type TdsStatus = 'EXPECTED' | 'RECEIVED' | 'MISMATCH';
/** Customer x Indian FY quarter (Apr-Jun = Q1): TDS withheld in INR vs the certificate (4-dp strings). */
export interface TdsQuarter {
  customer_id: string; customer: string; customer_code: string; fy: string; quarter: number; tds_withheld: string;
  receipts: number; certificate_no: string | null; certificate_date: string | null; certificate_amount: string | null;
  difference: string | null; status: TdsStatus;
}
export interface Aging {
  as_of: string; invoices: Inv[]; customers: Cust[]; buckets: Record<Bucket, string>; outstanding: string; ecl: string;
  /** Top-level buckets/outstanding/ecl are INR; by_currency holds the same totals per entity base currency. */
  base_currency: string; by_currency: Record<string, { buckets: Record<Bucket, string>; outstanding: string; ecl: string }>;
  udyam_unknown: boolean; receipts: Receipt[]; tds_quarters: TdsQuarter[];
  /** TDS withheld on live receipts in INR, by certificate status. */
  tds: { expected: string; received: string };
}
export interface Policy {
  legal_entity_id: string; name: string; dso_window_days: number; ecl_matrix: Record<Bucket, string>;
  stock_deduction: boolean; revision: number | null;
}
