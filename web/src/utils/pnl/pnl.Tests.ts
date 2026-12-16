import Decimal from 'decimal.js';
import { describe, expect, it } from 'vitest';
import { heatLevel, TOTAL_LINES } from './pnl';

describe('utils/pnl', () => {
  it('maps magnitude share to 0..4 and unknown / zero max to 0', () => {
    expect(heatLevel({ amount: '-50.0000', currency: 'GBP' }, new Decimal(100))).toBe(2);
    expect(heatLevel({ amount: '100.0000', currency: 'GBP' }, new Decimal(100))).toBe(4);
    expect(heatLevel(null, new Decimal(100))).toBe(0);
    expect(heatLevel({ amount: '5.0000', currency: 'GBP' }, new Decimal(0))).toBe(0);
    expect(TOTAL_LINES.has('net_profit')).toBe(true);
  });
});
