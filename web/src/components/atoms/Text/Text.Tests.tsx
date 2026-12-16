import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Text } from './Text.Component';

describe('atoms/Text', () => {
  it('renders a muted mono block line', () => {
    render(<Text tone="muted" size="xs" mono block>B0SYNTH001</Text>);
    const el = screen.getByText('B0SYNTH001');
    expect(el.tagName).toBe('SPAN');
    expect(el.className).toContain('text-muted');
    expect(el.className).toContain('font-code');
  });
});
