export interface AlertRoutingProps {
  workspace: string;
  csrf: string;
  preview: boolean;
  readOnly: boolean;
  onSessionExpired: () => void;
}

export interface Rule { rule_type: string; label: string; category: string; priority: 'major' | 'minor'; params: Record<string, string | number>;
  dedup_ttl_hours: number; escalate_after_hours: number; channels: string[]; recipients: string[]; enabled: boolean; revision: number | null }
export interface RuleList { items: Rule[]; users: { id: string; display_name: string }[]; email_configured: boolean }
