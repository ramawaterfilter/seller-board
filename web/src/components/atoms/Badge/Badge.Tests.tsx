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
  // Folded from the WP-02 root StatusBadge.test.tsx: every tone renders an icon AND a text label.
  for (const [tone, label] of [['success', 'Posted'], ['warning', 'STALE'], ['danger', 'Failed'], ['info', 'Estimate'],
    ['neutral', 'Unknown']] as const) {
    it(`${tone} renders an icon AND a text label`, () => {
      const { container } = render(<Badge tone={tone} label={label} />);
      expect(container.querySelector('svg')).not.toBeNull();
      expect(container.textContent).toBe(label);
      expect(container.querySelector('[data-tone]')?.getAttribute('data-tone')).toBe(tone);
    });
  }
});
