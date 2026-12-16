export interface ScreenProps { workspace: string; csrf: string; preview: boolean; readOnly: boolean; onSessionExpired: () => void }
export type Kind = 'factory' | 'store' | '3pl' | 'fba' | 'wfs' | 'other';
export interface Warehouse { id: string; code: string; name: string; kind: Kind; stock_source: 'shopify' | 'feed' | null;
  counts_from: 'shopify' | 'feed'; revision: number; locations: string[] }
export interface SeenLocation { source: 'shopify_location' | '3pl_file'; location: string; mapped: boolean;
  warehouse_id: string | null; revision: number | null }
export interface LocationsReply { warehouses: Warehouse[]; locations: SeenLocation[] }
