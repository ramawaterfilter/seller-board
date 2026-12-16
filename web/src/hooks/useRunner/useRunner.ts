import { useState } from 'react';
import { ApiError } from '../../api';

/** Run a write or download: busy flag, safe error text, 401 -> session expired, refresh on success. */
export function useRunner(onSessionExpired: () => void, refresh?: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function run(action: () => Promise<unknown>) {
    setBusy(true); setError('');
    try { await action(); refresh?.(); return true; }
    catch (err) {
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
      else setError(err instanceof Error ? err.message : 'Something went wrong.');
      return false;
    } finally { setBusy(false); }
  }
  return { busy, error, run };
}
