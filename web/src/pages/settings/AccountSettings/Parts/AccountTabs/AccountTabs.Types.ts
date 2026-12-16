export interface TabStore {
  id: string;
  name: string;
  channel: string;
  revision: number;
  tax_basis?: 'inclusive' | 'exclusive' | null;
  shipping_policy?: 'sum' | 'highest' | null;
  refund_booking?: 'refund_date' | 'order_date' | null;
  refunded_cogs_policy?: 'only_restocked' | 'zero_for_all' | null;
  pending_returns_unsellable?: boolean | null;
}
/** Sends one write; on success sets the notice and (unless told otherwise) reloads the page data. */
export type Write = (method: 'PATCH' | 'PUT' | 'POST', path: string, body: object, success: string,
  reloadAfter?: boolean) => Promise<boolean>;
export type Fail = (err: unknown, fallback: string) => void;

export interface PrivacyRequest { id: string; kind: 'export' | 'deletion'; note: string | null; requested_at: string; due_by: string }

export interface AuditRow {
  id: string; occurred_at: string; action: string; entity_type: string; entity_id: string | null;
  actor_email: string | null; actor_kind: string; before: unknown; after: unknown; trace_id: string | null;
}
