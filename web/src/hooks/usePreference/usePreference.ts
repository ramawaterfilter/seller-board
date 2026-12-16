import { useCallback, useState } from 'react';
import { readPreference, writePreference } from '../../services/storage';

/** A UI preference kept through services/storage (never PII, tokens or money). */
export function usePreference(key: string): [string | null, (value: string) => void] {
  const [value, setValue] = useState(() => readPreference(key));
  const set = useCallback((next: string) => { setValue(next); writePreference(key, next); }, [key]);
  return [value, set];
}
