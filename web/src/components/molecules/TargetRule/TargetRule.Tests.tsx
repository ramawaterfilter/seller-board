import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { TargetRule, TargetStatus } from './TargetRule.Component';

const inr = (amount: string) => ({ amount, currency: 'INR' });

describe('molecules/TargetRule', () => {
  it('shows progress, a clamped bar and the status with an icon', () => {
    render(<TargetRule label="Sales" item={{ metric: 'sales', target: inr('100.0000'), actual: inr('120.0000'),
      progress: '1.2000', status: 'on_track' }} />);
    expect(screen.getByText('Target 120%')).toBeTruthy();
    expect(screen.getByRole('progressbar', { name: 'Sales target progress' }).getAttribute('value')).toBe('100');
    expect(screen.getByText('On track').querySelector('svg')).not.toBeNull();
  });

  it('renders nothing without a target and a dash without a status', () => {
    const { container } = render(<TargetRule label="Sales" item={{ metric: 'sales', target: null, actual: null, progress: null, status: null }} />);
    expect(container.innerHTML).toBe('');
    render(<TargetStatus status={null} />);
    expect(screen.getByText('—')).toBeTruthy();
  });
});
