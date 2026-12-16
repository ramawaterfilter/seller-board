export interface AlertsProps {
  workspace: string;
  csrf: string;
  preview: boolean;
  readOnly: boolean;
  onSessionExpired: () => void;
}

export interface Alert { id: string; rule_type: string; label: string; category: string; priority: 'major' | 'minor';
  description: string; comment: string | null; raised_at: string; resolved_at: string | null; revision: number;
  store: string | null; sku: string | null; escalated: boolean; delivered: Record<string, string> }
export interface AlertList { items: Alert[]; open_by_category: Record<string, { major: number; minor: number }>; timezone: string }
