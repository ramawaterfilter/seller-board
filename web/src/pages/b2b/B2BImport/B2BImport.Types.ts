export interface B2BImportProps {
  workspace: string; preview: boolean; onSessionExpired: () => void; csrf: string;
  canWrite: boolean; canApprove: boolean;
}
export interface ImportProblem { row: number; field: string; code: string; message: string }
export interface ImportDuplicate { invoice_key: string; external_ref: string; source: string }
/** Invoice imports report documents and duplicates; price-list imports report valid rows, new lists and replaced prices. */
export interface ImportResult {
  rows: number; errors: ImportProblem[]; already_committed?: boolean;
  documents?: number; duplicates?: ImportDuplicate[];
  valid_rows?: number; lists_created?: number; replaced?: number;
}
export interface ImportedFile { id: string; file_name: string; row_count: number; documents: number; status: string; created_at: string }
