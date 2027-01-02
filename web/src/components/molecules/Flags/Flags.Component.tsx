/* Layer: molecules > Flags. Purpose: the data-quality flags on a figure as quiet badges
   (estimates are info, gaps are warnings); nothing when clean. */
import { Badge } from '../../atoms/Badge';
import type { FlagsProps } from './Flags.Types';

/** Display text per data-quality flag (unknown flags show their code). */
export const FLAG_LABELS: Record<string, string> = {
  COGS_MISSING: 'COGS missing', FX_MISSING: 'FX rate missing', AD_SPEND_ESTIMATE: 'Ad spend est.',
  AD_SPEND_MEMO: 'Ad spend: second source excluded',
  UNCLASSIFIED_FEE: 'Unclassified fees', PL_MODE_MISMATCH: 'P&L mode mismatch', ESTIMATE: 'Estimate',
  SHIPPING_COST_MISSING: 'Shipping profile missing', PICK_PACK_MISSING: 'Pick & pack profile missing',
  RETURN_COST_MISSING: 'Return cost profile missing',
  COURIER_UNMATCHED: 'Courier charges unmatched', COURIER_INVOICE_UNBALANCED: 'Courier invoice held',
  COURIER_PARTIAL: 'Some orders without courier charges',
  FULFILMENT_ESTIMATE: 'Fulfilment est.', PAYMENT_FEE_ESTIMATE: 'Payment fee est.', PAYMENT_FEE_PENDING: 'Payment fee pending',
};

export function Flags({ flags }: FlagsProps) {
  if (!flags.length) return null;
  return <span className="inline-flex flex-wrap gap-1">{flags.map(flag =>
    <Badge key={flag} tone={['AD_SPEND_ESTIMATE', 'AD_SPEND_MEMO', 'ESTIMATE'].includes(flag) ? 'info' : 'warning'}
      label={FLAG_LABELS[flag] ?? flag} />)}</span>;
}
