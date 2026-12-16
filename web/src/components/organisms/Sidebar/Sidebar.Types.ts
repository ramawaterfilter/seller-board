import type { ScreenId } from '../../../routes';

export interface SidebarProps {
  /** Current screen; null on pages that are not register screens. */
  screen: ScreenId | null;
  workspaceName: string;
  preview: boolean;
  go: (screen: ScreenId) => void;
  /** Opens the screen search (command palette). */
  onSearch: () => void;
}
