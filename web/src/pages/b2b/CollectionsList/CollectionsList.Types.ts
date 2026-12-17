export interface CollectionsProps {
  workspace: string; preview: boolean; onSessionExpired: () => void; csrf: string;
  canWrite: boolean; canApprove: boolean;
}
export const BUCKETS = ['0-30', '31-45', '46-60', '61-90', '>90'] as const;
export type Bucket = typeof BUCKETS[number];
export interface Inv {
  id: string; doc_no: string; doc_date: string; due_date: string; currency: string; grand_total: string; paid: string; tds: string;
  charges: string; credited: string; customer: string; customer_id: string; outstanding: string; outstanding_inr: string; age_days: number;
  bucket: Bucket; days_overdue: number; msme_flag: boolean | null; expected_tds: string; fx_gain: string; realisation_due_date: string | null;
  realisation_overdue: boolean;
}
export interface Cust {
  customer_id: string; customer: string; customer_code: string; outstanding: string; overdue: string; dso: string | null;
  ecl: string; credit_limit: string | null; available_credit: string | null; msme_overdue: number; buckets: Record<Bucket, string>;
}
export interface Receipt {
  id: string; receipt_date: string; mode: string; bank_ref: string | null; amount_received: string; currency: string;
  fx_rate: string; tds_withheld: string; bank_charges: string; reversal_of: string | null; reason: string | null; customer: string;
  reversed: boolean; allocated: string;
  /** F-M05: EXPECTED until a Form 16A / 26AS reference is recorded; null without TDS or when reversed. */
  tds_status: 'EXPECTED' | 'RECEIVED' | null; tds_form: string | null; certificate_ref: string | null; certificate_date: string | null;
}
export interface Aging {
  as_of: string; invoices: Inv[]; customers: Cust[]; buckets: Record<Bucket, string>; outstanding: string; ecl: string;
  udyam_unknown: boolean; receipts: Receipt[];
  /** TDS withheld on live receipts in INR, by certificate status. */
  tds: { expected: string; received: string };
}
export interface Policy {
  legal_entity_id: string; name: string; dso_window_days: number; ecl_matrix: Record<Bucket, string>;
  stock_deduction: boolean; revision: number | null;
}
