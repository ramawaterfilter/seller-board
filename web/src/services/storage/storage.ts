/* services/storage is the only module that touches browser storage. Preferences only: never
   PII, tokens or money responses (web/AGENTS.md P0). Storage can be blocked; reads fall back. */

export function readPreference(key: string): string | null {
  try { return localStorage.getItem(key); } catch { return null; }
}

export function writePreference(key: string, value: string): void {
  try { localStorage.setItem(key, value); } catch { /* storage blocked: keep the value for this session only */ }
}
