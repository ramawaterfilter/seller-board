/* Data-quality bar slot (SCR-130): sits on every screen. The bar renders
   quality flags passed by the caller; wiring arrives with WP-07/WP-17 (ad
   spend and alert flags). Empty shows a quiet freshness line, never zeros;
   `note` states why there is nothing to check yet (e.g. no reporting data). */
export interface QualityFlag { code: string; count: number }

export function DataQualityBarSlot({ flags = [], stale = false, note }: {
  flags?: QualityFlag[]; stale?: boolean; note?: string;
}) {
  return <div className="quality-bar" role="status" aria-label="Data quality">
    <span className="tiny muted">Data quality</span>
    {stale && <span className="tiny">STALE</span>}
    {flags.map(flag => <span key={flag.code} className="metric-flag tiny">
      {flag.code} · {flag.count}</span>)}
    {note && <span className="tiny">{note}</span>}
    {!stale && !flags.length && !note && <span className="tiny muted">No open issues</span>}
  </div>;
}
