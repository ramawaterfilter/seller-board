export interface WhenProps {
  /** ISO-8601 instant with offset, or null when there is none yet. */
  value: string | null;
  /** IANA timezone the instant is shown in; always explicit. */
  tz: string;
}
