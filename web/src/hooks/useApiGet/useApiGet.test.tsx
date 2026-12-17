import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { RETRY_MS, useApiGet } from './useApiGet';

const noop = () => undefined;  // stable, like the session callback screens pass
const ok = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });
const fail = (status: number) => new Response(JSON.stringify({ error: { code: 'X', message: 'Boom.', details: {}, trace_id: 't' } }), { status });

describe('useApiGet', () => {
  const fetchMock = vi.fn();
  beforeEach(() => { vi.useFakeTimers({ shouldAdvanceTime: true }); fetchMock.mockReset(); vi.stubGlobal('fetch', fetchMock); });
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

  it('retries a server error once and shows the data when the API answers again', async () => {
    fetchMock.mockResolvedValueOnce(fail(500)).mockResolvedValueOnce(ok({ n: 1 }));
    const { result } = renderHook(() => useApiGet<{ n: number }>('/x', 'ws', noop));
    await act(async () => { await vi.advanceTimersByTimeAsync(RETRY_MS); });
    await waitFor(() => expect(result.current.data).toEqual({ n: 1 }));
    expect(result.current.error).toBeUndefined();
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('shows the error after the one retry also fails', async () => {
    fetchMock.mockImplementation(async () => fail(502));  // a fresh body per call
    const { result } = renderHook(() => useApiGet('/x', 'ws', noop));
    await act(async () => { await vi.advanceTimersByTimeAsync(RETRY_MS); });
    await waitFor(() => expect(result.current.error).toBe('Boom.'));
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('does not retry a client error: a 4xx is an answer', async () => {
    fetchMock.mockImplementation(async () => fail(404));
    const { result } = renderHook(() => useApiGet('/x', 'ws', noop));
    await waitFor(() => expect(result.current.error).toBe('Boom.'));
    await act(async () => { await vi.advanceTimersByTimeAsync(RETRY_MS * 2); });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
