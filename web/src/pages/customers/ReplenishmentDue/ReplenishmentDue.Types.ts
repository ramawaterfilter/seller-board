export interface ReplenishmentDueProps {
  workspace: string;
  csrf: string;
  preview: boolean;
  readOnly: boolean;
  onSessionExpired: () => void;
}

export interface Cycle { id: string; variant_id: string; cycle_days: number; grace_days: number; revision: number; sku: string; title: string }
export interface CycleProduct { variant_id: string; sku: string; title: string; cycle_days: number; grace_days: number; buyers_due: number;
  repurchased: number; repurchase_rate: string | null }
export interface DueBuyer { buyer: string; market: string; sku: string; title: string; last_purchase: string; due_date: string;
  status: 'overdue' | 'due'; days: number }
export interface Replenishment { as_of: string; horizon: number; cycles: Cycle[]; products: CycleProduct[]; due: DueBuyer[] }
