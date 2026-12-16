export interface B2BImportProps {
  workspace: string; preview: boolean; onSessionExpired: () => void; csrf: string;
  canWrite: boolean; canApprove: boolean;
}
export interface ImportProblem { row: number; field: string; code: string; message: string }
export interface ImportDuplicate { invoice_key: string; external_ref: string; source: string }
export interface ImportResult { rows: number; documents: number; errors: ImportProblem[]; duplicates: ImportDuplicate[]; already_committed?: boolean }
export interface ImportedFile { id: string; file_name: string; row_count: number; documents: number; status: string; created_at: string }
