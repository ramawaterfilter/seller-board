export interface AccountingExportProps { workspace: string; preview: boolean; onSessionExpired: () => void; csrf: string; readOnly: boolean }

export interface AccountMap { pnl_line: string; default: string; account: string }
