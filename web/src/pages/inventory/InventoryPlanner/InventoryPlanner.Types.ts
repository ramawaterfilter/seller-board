import type { MoneyValue } from '../../../services/profit';

export interface InventoryPlannerProps {
  workspace: string;
  preview: boolean;
  onSessionExpired: () => void;
  onOpenSettings: (variantId: string) => void;
}

export interface PlanRow {
  warehouse_id: string; warehouse: string; variant_id: string; sku: string; title: string; as_of: string;
  available: number; reserved: number; damaged: number; incoming: number; ordered: number;
  velocity: string | null; days_of_cover: string | null; days_until_next_order: string | null;
  lead_days: number; target_days: number; reorder_qty: number; status: string; supplier: string | null;
  unit_cost: MoneyValue | null; stock_value: MoneyValue | null; potential_profit: MoneyValue | null;
  funds_needed: MoneyValue | null; profit_at_risk: MoneyValue | null; oos_days_90: number;
  missed_profit: MoneyValue | null; profit_forecast_30: MoneyValue | null; flags: string[];
}
export interface Warehouse { id: string; code: string; name: string; kind: string; locations: string[] }
export interface Planner { currency: string; as_of: string; warehouses: Warehouse[]; items: PlanRow[];
  totals: { stock_value: MoneyValue; funds_needed: MoneyValue; missed_profit: MoneyValue; reorder_now: number; unknown_value: number } }
