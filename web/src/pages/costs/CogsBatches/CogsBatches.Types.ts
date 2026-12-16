export interface CogsBatchesProps {
  variantId: string;
  workspace: string;
  csrf: string;
  preview: boolean;
  readOnly: boolean;
  onSessionExpired: () => void;
  onOpenBatches: (variantId: string) => void;
}

/** Form state for a batch; unit_cost stays the decimal string as typed. */
export interface BatchDraft { receipt_date: string; unit_cost: string; currency: string; comment: string }
