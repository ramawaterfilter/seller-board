import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { StatCard } from './StatCard.Component';

describe('molecules/StatCard', () => {
  it('shows label, figure and detail', () => {
    render(<StatCard label="% refunds (units)" value="0.9%" detail="22 of 2,355 units" />);
    expect(screen.getByText('0.9%').tagName).toBe('STRONG');
    expect(screen.getByText('22 of 2,355 units')).toBeTruthy();
  });
});
