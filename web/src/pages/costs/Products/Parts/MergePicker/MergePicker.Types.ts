import type { ProductItem } from '../../../../../services/costs';

export interface MergePickerProps {
  /** The duplicate being merged. */
  source: ProductItem;
  /** Every product row; the picker offers unmerged ones other than the source. */
  products: ProductItem[];
  busy: boolean;
  /** The last merge attempt's error, shown inside the dialog. */
  error?: string;
  onPick: (target: ProductItem) => void;
  onClose: () => void;
}
