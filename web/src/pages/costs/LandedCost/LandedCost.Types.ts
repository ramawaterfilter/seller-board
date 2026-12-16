import type { MoneyValue } from '../../../services/profit';

export interface LandedCostProps { workspace: string; csrf: string; preview: boolean; readOnly: boolean; onSessionExpired: () => void }

export interface Batch { id: string; sku: string; title: string; receipt_date: string; unit_cost: MoneyValue; currency: string; units_received: string | null;
  landed: boolean; duty_policy: string; cost_status: string; revision: number; source: string;
  elements: { element: string; amount: MoneyValue; currency: string; element_date: string; final: boolean; note: string | null }[] }

export interface ElementsDraft { units: string; duty: string; rows: Record<string, string>; day: string; final: boolean }
