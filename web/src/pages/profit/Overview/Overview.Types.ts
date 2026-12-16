import type { ReactNode } from 'react';
import type { Metrics } from '../../../services/profit';

export interface OverviewProps { workspace: string; preview: boolean; onSessionExpired: () => void; lockedChannel?: string }

/** A product-performance metric column: screen cell and export value. */
export interface MetricColumn { id: string; label: string; cell: (m: Metrics) => ReactNode; csv: (m: Metrics) => string }
