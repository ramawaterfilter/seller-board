import { useCallback, useEffect, useState } from 'react';
import { api, ApiError } from '../../services/http';

export interface Loaded<T> { data?: T; error?: string; loading: boolean; retry: () => void }

export const RETRY_MS = 3000;

/** A server error (5xx) or a dropped connection is often a moment (e.g. the API restarting);
    client errors (4xx) are answers and are shown at once. */
const transient = (error: unknown) =>
  error instanceof ApiError ? error.status === 0 || error.status >= 500 : error instanceof TypeError;

/** GET with abort on change; 401 hands control back to the session owner. A transient failure
    is retried once after RETRY_MS before the error is shown. */
export function useApiGet<T>(path: string | null, workspace: string, onSessionExpired: () => void): Loaded<T> {
  const [state, setState] = useState<{ data?: T; error?: string; loading: boolean }>({ loading: !!path });
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => setAttempt(n => n + 1), []);
  useEffect(() => {
    if (!path) { setState({ loading: false }); return; }
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    setState(current => ({ data: current.data, loading: true }));
    const load = (again: boolean) => api<T>(path, { headers: { 'X-Workspace-Id': workspace }, signal: controller.signal })
      .then(data => setState({ data, loading: false }))
      .catch(error => {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 401) onSessionExpired();
        else if (again && transient(error)) timer = setTimeout(() => void load(false), RETRY_MS);
        else setState({ loading: false, error: error instanceof Error ? error.message : 'Unable to load.' });
      });
    void load(true);
    return () => { controller.abort(); clearTimeout(timer); };
  }, [path, workspace, onSessionExpired, attempt]);
  return { ...state, retry };
}
