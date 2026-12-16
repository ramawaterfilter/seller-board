import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { formatMoney, MoneyText } from './Money.Component';

describe('atoms/Money', () => {
  it('rounds HALF_EVEN and groups INR in lakh/crore', () => {
    expect(formatMoney('1234567.8950', 'INR')).toBe('₹12,34,567.90');
    expect(formatMoney('-178541.3450', 'GBP')).toBe('-£178,541.34');
  });
  it('renders unknown money as a dash, never 0', () => {
    render(<MoneyText value={null} />);
    expect(screen.getByLabelText('unavailable').textContent).toBe('—');
  });
});
