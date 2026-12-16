import { describe, expect, it } from 'vitest';
import { multiple, percent, signedPercent } from './format';

describe('ratio formatting (null is a dash, never 0)', () => {
  it('formats ratios HALF_EVEN', () => {
    expect(percent('0.12345')).toBe('12.3%');
    expect(percent('0.00125', 2)).toBe('0.12%');
    expect(multiple('2.345')).toBe('2.34×');
    expect(signedPercent('0.1')).toBe('+10.0%');
    expect(signedPercent('-0.1')).toBe('-10.0%');
  });
  it('renders null as a dash or an explicit label', () => {
    expect(percent(null)).toBe('—');
    expect(multiple(undefined)).toBe('—');
    expect(signedPercent(null)).toBe('Comparison unavailable');
  });
});
