import type { ReactNode } from 'react';
import type { MoneyValue } from '../../../services/profit';

export interface Profile {
  id: string; store_id: string | null; variant_id: string | null; kind: 'shipping' | 'pick_pack'; name: string;
  cost_per_unit: MoneyValue | null; per_order: MoneyValue | null; per_item: MoneyValue | null;
  first_x: number | null; first_x_rate: MoneyValue | null; starts_on: string; ends_on: string | null; revision: number;
}
export interface StorePolicy { id: string; name: string; shipping_policy: 'sum' | 'highest'; revision: number }
export interface ProductOption { variant_id: string; sku: string; title: string }
export type Fields = Record<string, string>;

export interface ShippingProfilesProps {
  workspace: string; csrf: string; preview: boolean; readOnly: boolean; onSessionExpired: () => void;
  /** The courier actuals block (CON-32) rendered last with the store list. The caller wires it because
      screen folders never import each other. */
  renderCourier?: (stores: StorePolicy[]) => ReactNode;
}
