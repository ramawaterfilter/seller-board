export interface InclusionRule {
  id: string; store_id: string | null; rule_type: 'status' | 'channel' | 'tag'; value: string;
  retain_costs: boolean; treat_as_rto: boolean; revision: number;
}
export interface StoreOption { id: string; name: string; active: boolean }
export type Observed = Record<'statuses' | 'channels' | 'tags', string[]>;

export interface OrderRulesProps {
  workspace: string; csrf: string; preview: boolean; readOnly: boolean; onSessionExpired: () => void;
}
