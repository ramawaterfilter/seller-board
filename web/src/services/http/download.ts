import { ApiError } from '../../api';

/** Fetch an authenticated file and hand it to the browser (services/http owns fetch). */
export async function downloadFile(path: string, workspace: string, fallbackName: string, init: RequestInit = {}) {
  const response = await fetch(`/api/v1${path}`, { ...init, credentials: 'same-origin', cache: 'no-store',
    headers: { 'X-Workspace-Id': workspace, ...(init.headers ?? {}) } });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status, body?.error?.message ?? 'The file could not be produced.');
  }
  const name = /filename="([^"]+)"/.exec(response.headers.get('content-disposition') ?? '')?.[1] ?? fallbackName;
  const url = URL.createObjectURL(await response.blob());
  Object.assign(document.createElement('a'), { href: url, download: name }).click();
  URL.revokeObjectURL(url);
}
