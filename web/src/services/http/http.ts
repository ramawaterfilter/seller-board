/* services/http is the only module that calls fetch: /api/v1 prefix, same-origin cookies, JSON,
   timeout, the error envelope (ApiError with trace id), and writes with workspace + CSRF headers. */

export class ApiError extends Error {
  /** `code` is the stable error-envelope code (e.g. DISCOUNT_REASON_REQUIRED) when the API sent one. */
  constructor(public status: number, message: string, public traceId?: string, public code?: string) {
    super(message);
  }
}

export async function api<T>(path: string, options: RequestInit & { timeoutMs?: number } = {}): Promise<T> {
  const { timeoutMs = 15000, ...init } = options;
  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, {
      ...init, credentials: 'same-origin', cache: 'no-store',
      headers: { ...(init.body ? { 'Content-Type': 'application/json' } : {}), ...init.headers },
      signal: init.signal
        ? AbortSignal.any([init.signal, AbortSignal.timeout(timeoutMs)])
        : AbortSignal.timeout(timeoutMs),
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    throw new ApiError(0, 'Cannot reach the API. Check that the API server is running, then try again.');
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status,
      body?.error?.message ?? 'The request could not be completed. Please try again.',
      body?.error?.trace_id, body?.error?.code);
  }
  return response.status === 204 ? undefined as T : response.json() as Promise<T>;
}

/** A write with the workspace and CSRF headers. Amounts in `body` stay decimal strings. */
export function send<T>(method: 'POST' | 'PUT' | 'PATCH' | 'DELETE', path: string, workspace: string,
  csrf: string, body?: unknown): Promise<T> {
  return api<T>(path, {
    method, headers: { 'X-Workspace-Id': workspace, 'X-CSRF-Token': csrf },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}
