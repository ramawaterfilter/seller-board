import type { MoneyValue } from '../../../../../services/profit';

export interface ReturnProfile {
  id: string; store_id: string | null; name: string; return_ship_per_item: MoneyValue; proc_per_package: MoneyValue;
  proc_per_item: MoneyValue; starts_on: string; ends_on: string | null; revision: number;
  surcharges: { country: string; amount: MoneyValue }[];
}

export interface ReturnProfilesProps {
  workspace: string; csrf: string; preview: boolean; readOnly: boolean; onSessionExpired: () => void;
  stores: { id: string; name: string }[];
}
