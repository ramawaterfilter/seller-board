import type { ReactNode } from 'react';
import type { ScreenId } from '../../../routes';
import type { MoneyValue } from '../../../services/profit';
import type { QualityCheck } from '../DataQualityBar/DataQualityBar.Types';

export type MissingTab = 'cogs' | 'courier' | 'payment_fees' | 'other';

export interface CogsItem {
  variant_id: string; sku: string | null; title: string | null; store: string; currency: string;
  units: number; first_day: string; last_day: string;
  /** Only on `others`: why the row is outside the data-quality count. */
  note?: 'hidden' | 'merged' | 'unmapped';
}
export interface OrderItem {
  order_id: string; order_ref: string | null; store: string; day: string;
  issue?: 'estimated' | 'missing'; fee?: MoneyValue | null;
}
export interface StoreRef { id: string; name: string }

/** GET /api/v1/data-quality/items (first 500 rows; `total` is the full count). */
export interface MissingItems<T> {
  kind: string; from: string; to: string; currency: string; total: number; items: T[]; stores: StoreRef[];
  /** COGS only: hidden / merged products and lines without a product match (not in the count). */
  others?: CogsItem[];
}

export interface MissingDataProps {
  open: boolean;
  onClose: () => void;
  workspace: string;
  onSessionExpired: () => void;
  /** Report filter query of the bar (same scope and period). */
  query: string;
  checks: QualityCheck[];
  go: (screen: ScreenId) => void;
  /** Called after an upload so the bar's counts refresh. */
  onChanged: () => void;
  /** Upload areas; absent for read-only users. */
  renderCogsUpload?: (done: () => void) => ReactNode;
  renderCourierUpload?: (stores: StoreRef[], done: () => void) => ReactNode;
}
