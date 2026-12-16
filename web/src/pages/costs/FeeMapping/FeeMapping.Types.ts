export interface FeeMappingProps {
  workspace: string;
  csrf: string;
  preview: boolean;
  readOnly: boolean;
  onSessionExpired: () => void;
}
