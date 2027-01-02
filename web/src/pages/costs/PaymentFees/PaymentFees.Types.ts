import type { MoneyValue } from '../../../services/profit';

export interface Rule {
  id: string; store_id: string | null; payment_method: 'any' | 'prepaid' | 'cod'; gateway: string | null; name: string;
  mode: 'rule' | 'auto';
  platform_pct: string; gateway_pct: string; fixed_fee: MoneyValue; starts_on: string; ends_on: string | null; revision: number;
}
export interface StoreOption { id: string; name: string; active: boolean }
export type Fields = Record<string, string>;

export interface PaymentFeesProps {
  workspace: string; csrf: string; preview: boolean; readOnly: boolean; onSessionExpired: () => void;
}
