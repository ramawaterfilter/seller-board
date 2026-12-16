import type { Flag } from '../../../services/profit';

export interface FlagsProps {
  /** Data-quality flags on a figure (COGS_MISSING, FX_MISSING, ...). Empty renders nothing. */
  flags: Flag[];
}
