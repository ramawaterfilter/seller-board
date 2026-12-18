export interface CostImportProps { workspace: string; csrf: string; preview: boolean; readOnly: boolean; onSessionExpired: () => void;
  /** Import panel only (missing data dialog); onApplied runs after a successful apply. */
  compact?: boolean; onApplied?: () => void }

/** `unchanged`: rows matching an existing batch with the same cost and date (skipped re-sends). */
export interface ImportResult { rows: number; valid_rows: number; unchanged?: number; errors: ImportProblem[]; batches?: number; already_applied?: boolean }
export interface ImportProblem { row: number; field: string; message: string }
export interface Feed { id: string; name: string; url: string; active: boolean; last_run_at: string | null; last_status: string | null;
  last_rows: number | null; revision: number; /** row errors of the last run (first 200) */ last_errors: ImportProblem[] }
export interface AppliedFile { id: string; source: string; file_name: string; row_count: number; batches: number; created_at: string }
