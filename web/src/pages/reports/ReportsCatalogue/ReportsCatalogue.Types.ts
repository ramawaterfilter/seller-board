export interface ReportsCatalogueProps { workspace: string; preview: boolean; onSessionExpired: () => void; csrf: string; readOnly: boolean }

export interface ExportRow { id: string; report_code: string; format: string; rows: number; file_name: string; size: number; created_at: string; schedule_id: string | null }
