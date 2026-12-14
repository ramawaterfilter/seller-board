import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { formatMoney, Money } from './components/ui/Money';

afterEach(cleanup);

describe('Money (WP-02)', () => {
  it("formats '1234.5000' INR as ₹1,234.50", () => {
    expect(formatMoney('1234.5000', 'INR')).toBe('₹1,234.50');
  });

  it('formats GBP, EUR and USD symbols', () => {
    expect(formatMoney('1234.5000', 'GBP')).toBe('£1,234.50');
    expect(formatMoney('1234.5000', 'EUR')).toBe('€1,234.50');
    expect(formatMoney('1234.5000', 'USD')).toBe('$1,234.50');
  });

  it('rounds HALF_EVEN to 2 dp', () => {
    expect(formatMoney('1.0150', 'INR')).toBe('₹1.02');
    expect(formatMoney('1.0250', 'INR')).toBe('₹1.02');
    expect(formatMoney('1.0050', 'INR')).toBe('₹1.00');
    expect(formatMoney('-1.0150', 'INR')).toBe('-₹1.02');
  });

  it('keeps 4-dp zero and big values exact', () => {
    expect(formatMoney('0.0000', 'INR')).toBe('₹0.00');
    expect(formatMoney('1234567.8910', 'INR')).toBe('₹12,34,567.89');   // Indian grouping
    expect(formatMoney('-104217539.0000', 'INR')).toBe('-₹10,42,17,539.00');
    expect(formatMoney('1234567.8910', 'USD')).toBe('$1,234,567.89');
  });

  it('renders an unavailable placeholder for a malformed wire value', () => {
    expect(formatMoney('not-a-number', 'INR')).toBeNull();
    const { container } = render(<Money value="oops" currency="INR" />);
    expect(container.textContent).toContain('—');
  });

  it('rejects a number value at the type level', () => {
    // @ts-expect-error wire values are 4-dp strings, never JS numbers
    expect(() => render(<Money value={1234.5} currency="INR" />)).not.toThrow();
  });
});
