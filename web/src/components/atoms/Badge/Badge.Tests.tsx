import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Badge } from './Badge.Component';

describe('atoms/Badge', () => {
  it('always shows text with the tone (never colour alone)', () => {
    render(<Badge tone="warning" label="Stale" />);
    const badge = screen.getByText('Stale');
    expect(badge.getAttribute('data-tone')).toBe('warning');
    expect(badge.querySelector('svg')).toBeTruthy();
  });
});
