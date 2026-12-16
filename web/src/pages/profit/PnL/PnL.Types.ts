export interface PnLProps { workspace: string; preview: boolean; onSessionExpired: () => void }
export type Basis = 'compat' | 'cm';
export type Grain = 'month' | 'day';
export type Compare = 'none' | 'previous' | 'yoy';
