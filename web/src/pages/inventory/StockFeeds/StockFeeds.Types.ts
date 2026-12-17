export interface ScreenProps { workspace: string; csrf: string; preview: boolean; readOnly: boolean; onSessionExpired: () => void }
export interface FeedProblem { row: number; field: string; message: string }
export interface FeedRun { trigger: 'manual' | 'schedule' | 'validate'; status: string; rows: number | null; snapshots: number | null;
  created_at: string; problems: FeedProblem[]; locations: string[] }
export interface StockFeed { id: string; name: string; url: string; active: boolean; interval_minutes: number;
  last_run_at: string | null; last_status: string | null; last_rows: number | null; revision: number; last_run: FeedRun | null }
export interface RunResult { status: string; rows: number | null; valid_rows: number; snapshots: number;
  skipped: { not_stock?: number; shopify_counts?: number }; problems: FeedProblem[]; locations: string[] }
