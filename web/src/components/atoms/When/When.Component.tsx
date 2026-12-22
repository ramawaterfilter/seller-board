/* Layer: atoms > When. Purpose: an instant rendered in an explicit timezone (never the browser
   default) with the zone named next to the time (owner request 2026-12-22: every time in the app
   says its timezone); the raw value and IANA zone stay in the title. en-IN gives IST for India
   and an unambiguous GMT offset elsewhere; 24-hour clock. */
import type { WhenProps } from './When.Types';

export function When({ value, tz }: WhenProps) {
  if (!value) return <span>Not yet</span>;
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return <span>Unavailable</span>;
  try {
    return <time dateTime={value} title={`${value} · ${tz}`}>{new Intl.DateTimeFormat('en-IN', {
      year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
      hour12: false, timeZone: tz, timeZoneName: 'short',
    }).format(date)}</time>;
  } catch { return <time dateTime={value}>{value}</time>; }
}
