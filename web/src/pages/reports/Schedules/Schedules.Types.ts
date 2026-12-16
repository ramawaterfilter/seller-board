export interface SchedulesProps { workspace: string; preview: boolean; onSessionExpired: () => void; csrf: string; readOnly: boolean }

export interface Schedule { id: string; name: string; report_code: string; frequency: string; hour: number; timezone: string; format: string;
  destination: string; destination_ref: string | null; delivery: string; link_expires_at: string | null; last_run_at: string | null;
  next_run_at: string | null; enabled: boolean; revision: number; link?: string }
