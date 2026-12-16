import type { Grant } from '../../../services/auth';

export interface HelpProps { workspace: string; csrf: string; grants: Grant[]; preview: boolean; onSessionExpired: () => void }
export interface Calc { id: string; name: string; formula: string; golden_vectors: string[] }
