import type { ReactNode } from 'react';
import type { ScreenId } from '../../../routes';
import type { StoreRef } from '../MissingData/MissingData.Types';
import type { MoneyValue } from '../../../services/profit';

export type Severity = 'error' | 'warning' | 'info';

export interface QualityCheck {
  code: string; label: string; severity: Severity; count: number | null; amount: MoneyValue | null;
  share: string | null; detail: string; screen: string | null; source: string | null;
}

export interface SourceFreshness {
  source: string; store_id: string; store_name: string; last: string | null; age_hours: number | null;
  status: 'FRESH' | 'STALE' | 'MISSING';
}

/** GET /api/v1/data-quality (SCR-130). */
export interface DataQuality {
  status: 'fresh' | 'issues' | 'error'; issue_count: number; from: string; to: string; currency: string;
  checks: QualityCheck[]; sources: SourceFreshness[];
}

export interface DataQualityBarProps {
  workspace: string;
  /** Preview / signed-out: no API call, only the quiet `note`. */
  preview: boolean;
  onSessionExpired: () => void;
  go: (screen: ScreenId) => void;
  note?: string;
  /** Upload areas in the Missing data dialog; absent for read-only users. */
  renderCogsUpload?: (done: () => void) => ReactNode;
  renderCourierUpload?: (stores: StoreRef[], done: () => void) => ReactNode;
  mapSku?: (storeId: string, channelSku: string, variantId: string) => Promise<unknown>;
}
