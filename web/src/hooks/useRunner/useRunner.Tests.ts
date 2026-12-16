import { act, renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ApiError } from '../../services/http';
import { useRunner } from './useRunner';

describe('hooks/useRunner', () => {
  it('refreshes on success and on a 409 stale revision, expires the session on 401', async () => {
    const expired = vi.fn(), refresh = vi.fn();
    const { result } = renderHook(() => useRunner(expired, refresh));
    await act(async () => { await result.current.run(async () => undefined); });
    await act(async () => { await result.current.run(async () => { throw new ApiError(409, 'Changed by someone else.'); }); });
    expect(refresh).toHaveBeenCalledTimes(2);
    expect(result.current.error).toBe('Changed by someone else.');
    await act(async () => { await result.current.run(async () => { throw new ApiError(401, 'x'); }); });
    expect(expired).toHaveBeenCalledOnce();
  });
});
