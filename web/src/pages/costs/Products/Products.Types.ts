export interface ProductsProps {
  workspace: string;
  csrf: string;
  preview: boolean;
  /** No costing.write, demo or preview: no hide / show controls. */
  readOnly: boolean;
  onSessionExpired: () => void;
  onOpenBatches: (variantId: string) => void;
}
