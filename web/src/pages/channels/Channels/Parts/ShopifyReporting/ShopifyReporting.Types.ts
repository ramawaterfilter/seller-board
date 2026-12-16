export interface LinkedConnection {
  id: string; country: string; timezone: string | null; revision: number;
  store_id: string | null; sync_due: boolean; normalized_at: string | null;
}

export interface Store { id: string; name: string; channel: string; market: string; active: boolean }

export interface Summary {
  catalogue: { variants_created: number; sku_maps_added: number };
  inventory: { snapshots: number; unmapped_locations: string[]; unmapped_items: number };
  orders: { orders_written: number; orders_unchanged: number; orders_invalid: number; refund_rows: number; unmapped_skus: string[]; flags: Record<string, number> };
}

export interface Day { day: string; raw_orders: number; ledger_orders: number; matched: boolean;
  raw_total: { amount: string; currency: string } | null; ledger_total: { amount: string; currency: string } | null }

export interface Gdpr { id: string; topic: string; received_at: string; due_by: string; handled_at: string | null }

export interface ShopifyReportingProps {
  c: LinkedConnection; workspace: string; csrf: string; stores: Store[]; disabled: boolean;
  onChanged: () => void; onSessionExpired: () => void;
}
