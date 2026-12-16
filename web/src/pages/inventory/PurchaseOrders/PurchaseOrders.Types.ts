import type { MoneyValue } from '../../../services/profit';

export interface PurchaseOrdersProps {
  workspace: string;
  csrf: string;
  preview: boolean;
  readOnly: boolean;
  onSessionExpired: () => void;
}

export interface PoLine { id: string; variant_id: string; sku: string; title: string; qty: number; unit_price: MoneyValue;
  shipped_qty: number; received_qty: number; discrepancy: number | null }
export interface Po { id: string; number: string; supplier: string; supplier_id: string; warehouse: string; status: string;
  currency: string; freight: MoneyValue; ordered_on: string | null; expected_on: string | null; revision: number;
  lines: PoLine[]; value: MoneyValue; units: number; shipped_units: number; received_units: number; pct_received: string | null }
export interface Supplier { id: string; name: string; currency: string }
export interface Warehouse { id: string; code: string }
