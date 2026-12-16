import { useCallback, useEffect, useState } from 'react';
import { api, ApiError } from '../../services/http';

export interface Loaded<T> { data?: T; error?: string; loading: boolean; retry: () => void }

/** GET with abort on change; 401 hands control back to the session owner. */
export function useApiGet<T>(path: string | null, workspace: string, onSessionExpired: () => void): Loaded<T> {
  const [state, setState] = useState<{ data?: T; error?: string; loading: boolean }>({ loading: !!path });
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => setAttempt(n => n + 1), []);
  useEffect(() => {
    if (!path) { setState({ loading: false }); return; }
    const controller = new AbortController();
    setState(current => ({ data: current.data, loading: true }));
    api<T>(path, { headers: { 'X-Workspace-Id': workspace }, signal: controller.signal })
      .then(data => setState({ data, loading: false }))
      .catch(error => {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 401) onSessionExpired();
        else setState({ loading: false, error: error instanceof Error ? error.message : 'Unable to load.' });
      });
    return () => controller.abort();
  }, [path, workspace, onSessionExpired, attempt]);
  return { ...state, retry };
}
