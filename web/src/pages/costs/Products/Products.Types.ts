export interface ProductsProps {
  workspace: string;
  preview: boolean;
  onSessionExpired: () => void;
  onOpenBatches: (variantId: string) => void;
}
