export interface TrendsProps { workspace: string; preview: boolean; onSessionExpired: () => void }
export type TrendCompare = 'none' | 'previous' | 'yoy';
export type TrendSort = 'total' | 'label';
