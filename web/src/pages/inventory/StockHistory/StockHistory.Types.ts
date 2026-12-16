export interface StockHistoryProps {
  workspace: string;
  preview: boolean;
  onSessionExpired: () => void;
}

export interface Recon { warehouse: string; warehouse_id: string; variant_id: string; sku: string; title: string; open: number;
  received: number; shipped: number; removed: number; adjust: number; close_reported: number | null; close_calc: number;
  variance: number | null; status: string }
export interface DayStock { day: string; available: number; reserved: number }
export interface History { from: string; to: string; items: Recon[]; series: DayStock[] }
