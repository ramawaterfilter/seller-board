import type { ReactNode } from 'react';
import { DirectoryContext, EMPTY_DIRECTORY, type DirectoryStore } from '../hooks/useWorkspaceDirectory';

/** render() wrapper that gives a screen the shell's workspace directory (reporting currency, stores). */
export const withDirectory = (reportingCurrency: string, stores: Partial<DirectoryStore>[] = []) =>
  ({ children }: { children: ReactNode }) => <DirectoryContext.Provider
    value={{ ...EMPTY_DIRECTORY, reportingCurrency, stores: stores as DirectoryStore[] }}>{children}</DirectoryContext.Provider>;
