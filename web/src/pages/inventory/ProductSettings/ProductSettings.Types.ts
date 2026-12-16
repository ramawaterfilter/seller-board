export interface ProductSettingsProps {
  workspace: string;
  csrf: string;
  preview: boolean;
  readOnly: boolean;
  onSessionExpired: () => void;
  variantId: string;
}

export interface Settings { variant_id: string; supplier_id: string | null; mfg_days: number; ship_days: number; buffer_days: number;
  target_days: number; safety_stock: number; growth_pct: string; season: string; weights: string[]; moq: number | null;
  carton: number | null; pipeline_basis: boolean; revision: number | null }
export interface Supplier { id: string; name: string }
