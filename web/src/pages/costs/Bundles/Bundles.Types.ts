import type { MoneyValue } from '../../../services/profit';

export interface BundlesProps { workspace: string; csrf: string; preview: boolean; readOnly: boolean; onSessionExpired: () => void }

export interface BundleRow { variant_id: string; sku: string; title: string; unit_cost: MoneyValue | null;
  components: { variant_id: string; sku: string; title: string; units: string; unit_cost: MoneyValue | null }[] }

export interface ProductOption { variant_id: string; sku: string; title: string }
