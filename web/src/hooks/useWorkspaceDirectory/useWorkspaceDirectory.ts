import { createContext, useContext, useEffect, useState } from 'react';
import { api, ApiError } from '../../services/http';

export interface DirectoryStore {
  id: string; name: string; channel: string; market: string; currency: string; active: boolean;
  legal_entity_id: string | null;
}
export interface DirectoryEntity { id: string; name: string; country?: string; active: boolean }
export interface WorkspaceDirectory {
  reportingCurrency: string; demo: boolean; stores: DirectoryStore[]; entities: DirectoryEntity[];
}

export const EMPTY_DIRECTORY: WorkspaceDirectory = { reportingCurrency: '', demo: false, stores: [], entities: [] };

/** Active stores, legal entities and the reporting currency for the shell filters. Failures fall
    back to an empty directory (filters show "all"); the page reports its own load errors. */
export function useWorkspaceDirectory(workspace: string, preview: boolean, onSessionExpired: () => void): WorkspaceDirectory {
  const [directory, setDirectory] = useState<WorkspaceDirectory>(EMPTY_DIRECTORY);
  useEffect(() => {
    setDirectory(EMPTY_DIRECTORY);
    if (preview || !workspace) return;
    const controller = new AbortController();
    const get = <T,>(path: string) => api<T>(path, { headers: { 'X-Workspace-Id': workspace }, signal: controller.signal });
    Promise.all([
      get<{ reporting_currency: string; demo_mode: boolean }>('/workspace/settings'),
      get<{ stores: DirectoryStore[] }>('/stores'),
      get<{ legal_entities: DirectoryEntity[] }>('/legal-entities'),
    ]).then(([settings, stores, entities]) => setDirectory({
      reportingCurrency: settings.reporting_currency, demo: settings.demo_mode,
      stores: stores.stores.filter(s => s.active), entities: entities.legal_entities.filter(e => e.active),
    })).catch(err => {
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
    });
    return () => controller.abort();
  }, [workspace, preview, onSessionExpired]);
  return directory;
}

/* The shell's directory for screens (App provides it; screens rendered alone see the empty one). */
export const DirectoryContext = createContext<WorkspaceDirectory>(EMPTY_DIRECTORY);

const COMMON_CURRENCIES = ['INR', 'GBP', 'USD', 'EUR'];

/** Currency of a money form: the user's pick, else the form store's currency, else the workspace
    reporting currency; '' while none is known (the select then asks for a choice, never a silent
    INR). `options` always contains `value`. */
export function useFormCurrency(picked: string, storeId?: string | null, base = COMMON_CURRENCIES) {
  const { stores, reportingCurrency } = useContext(DirectoryContext);
  const value = picked || stores.find(s => s.id === storeId)?.currency || reportingCurrency;
  // '' leads the list while unknown so the required select shows "Choose currency".
  return { value, options: !value ? ['', ...base] : base.includes(value) ? base : [...base, value] };
}
