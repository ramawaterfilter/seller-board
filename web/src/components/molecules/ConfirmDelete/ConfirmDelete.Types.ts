export interface ConfirmDeleteProps {
  /** What is deleted, for the accessible name ("Delete <name>"). */
  name: string;
  onConfirm: () => void;
  busy?: boolean;
  /** Visible first-step label (default "Delete"). */
  label?: string;
}
