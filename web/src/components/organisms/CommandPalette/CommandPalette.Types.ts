import type { ScreenId } from '../../../routes';

export interface CommandPaletteProps {
  open: boolean;
  /** Called on Ctrl K / Cmd K anywhere in the app. */
  onOpen: () => void;
  onClose: () => void;
  onPick: (screen: ScreenId) => void;
}
