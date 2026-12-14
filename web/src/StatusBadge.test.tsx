import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { StatusBadge } from './components/ui/StatusBadge';
import { StaleBadge } from './components/ui/StaleBadge';

afterEach(cleanup);

const CASES = [
  ['success', 'Posted'],
  ['warning', 'STALE'],
  ['danger', 'Failed'],
  ['info', 'Estimate'],
  ['neutral', 'Unknown'],
] as const;

describe('StatusBadge colour-blind safety (WP-02)', () => {
  for (const [tone, label] of CASES) {
    it(`${tone} renders an icon AND a text label`, () => {
      const { container } = render(<StatusBadge tone={tone} label={label} />);
      expect(container.querySelector('svg')).not.toBeNull();
      expect(container.textContent).toContain(label);
      expect(container.querySelector('[data-tone]')?.getAttribute('data-tone')).toBe(tone);
    });
  }

  it('StaleBadge flips tone and label with staleness', () => {
    const fresh = render(<StaleBadge stale={false} />);
    expect(fresh.container.textContent).toBe('fresh');
    fresh.unmount();
    const stale = render(<StaleBadge stale={true} />);
    expect(stale.container.textContent).toBe('STALE');
    expect(stale.container.querySelector('svg')).not.toBeNull();
  });
});
