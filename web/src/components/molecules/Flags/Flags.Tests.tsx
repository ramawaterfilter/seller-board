import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Flags } from './Flags.Component';

describe('molecules/Flags', () => {
  it('renders nothing when clean and a labelled badge per flag', () => {
    const { container, rerender } = render(<Flags flags={[]} />);
    expect(container.textContent).toBe('');
    rerender(<Flags flags={['COGS_MISSING', 'AD_SPEND_ESTIMATE']} />);
    expect(container.querySelectorAll('[data-tone="warning"]').length).toBe(1);
    expect(container.querySelectorAll('[data-tone="info"]').length).toBe(1);
    expect(screen.getAllByText(/./).length).toBeGreaterThan(0);
  });
});
