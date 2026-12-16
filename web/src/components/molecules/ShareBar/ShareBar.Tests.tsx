import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ShareBar } from './ShareBar.Component';

describe('molecules/ShareBar', () => {
  it('draws one hidden segment per share with its width', () => {
    const { container } = render(<ShareBar segments={[{ key: 'a', percent: 45.5 }, { key: 'b', percent: 20, color: 4 }]} />);
    expect(container.firstElementChild!.getAttribute('aria-hidden')).toBe('true');
    const seg = container.querySelector('[data-segment="1"]') as HTMLElement;
    expect(seg.style.width).toBe('20%');
    expect(seg.className).toBe('bg-chart-4');
  });
});
