import type { MoneyValueLike } from '../../../components/atoms';

export interface MarketplaceUploadsProps {
  workspace: string; preview: boolean; onSessionExpired: () => void; csrf: string;
  /** costing.write: upload, commit and fee coverage. */
  canWrite: boolean;
  /** users.manage: undo a batch. */
  isAdmin: boolean;
}
export type Marketplace = 'amazon' | 'walmart';
export type ReportType = 'orders' | 'refunds' | 'fees' | 'settlements';
export interface UploadStore { id: string; name: string; channel: Marketplace; currency: string; timezone: string }
export interface UploadBatch {
  id: string; store_id: string; store_name: string; channel: Marketplace; report_type: ReportType; file_name: string;
  row_count: number; status: 'committed' | 'undone'; created_at: string; created_by: string;
  fee_coverage: 'current' | 'superseded' | 'none';
}
export interface UploadsData {
  stores: UploadStore[]; batches: UploadBatch[];
  summary: { active_records: number; unlinked_records: number; last_import: string | null };
}
export interface ImportProblem { row: number; field: string; code: string; message: string }
export interface PreviewRow { row: number; reference: string; status: 'new' | 'duplicate' | 'skipped' | 'error'; reason: string }
export interface ImportResult {
  rows: number; new_count: number; duplicate_count: number; errors: ImportProblem[]; warnings: string[];
  can_commit: boolean; batch_id: string | null; preview: PreviewRow[];
}
export interface ReconciliationItem {
  store_name: string; channel: Marketplace; settlement_id: string; date: string; deposit: MoneyValueLike; linked: MoneyValueLike;
  movement_count: number; difference: MoneyValueLike; state: 'no_linked_movements' | 'balanced' | 'variance';
}
export interface Reconciliation { items: ReconciliationItem[]; unlinked_records: number }
