import { useState } from 'react';
import { ApiError } from '../../services/http';

/** Run a write or download: busy flag, safe error text, 401 -> session expired, refresh on success.
    A 409 (stale revision) also refreshes, so the screen shows the current version next to the error. */
export function useRunner(onSessionExpired: () => void, refresh?: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function run(action: () => Promise<unknown>) {
    setBusy(true); setError('');
    try { await action(); refresh?.(); return true; }
    catch (err) {
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
      else setError(err instanceof Error ? err.message : 'Something went wrong.');
      if (err instanceof ApiError && err.status === 409) refresh?.();
      return false;
    } finally { setBusy(false); }
  }
  return { busy, error, run };
}
