/** Same shapes as AccountTabs' Write / Fail (a part may not import a sibling part). */
type Write = (method: 'PATCH' | 'PUT' | 'POST', path: string, body: object, success: string,
  reloadAfter?: boolean) => Promise<boolean>;
type Fail = (err: unknown, fallback: string) => void;

export interface Period {
  id: string; period_key: string; starts_at: string; ends_at: string; is_closed: boolean;
  closed_at: string | null; closed_by: string | null; close_hash: string | null; revision: number;
}
export interface LatePosting {
  posted_period_key: string; original_period_key: string; lineage: string;
  orders: number; refunds: number; fees: number;
}
export interface Drift { period_key: string; drift: boolean; code: string | null }
export interface PeriodsTabProps {
  workspace: string; tz: string; write: Write; fail: Fail; canClose: boolean; canReopen: boolean; disabled: boolean;
}
