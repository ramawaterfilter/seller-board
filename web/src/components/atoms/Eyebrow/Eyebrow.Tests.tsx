import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Eyebrow } from './Eyebrow.Component';

describe('atoms/Eyebrow', () => {
  it('renders capitals as text, accent by default, muted for nav groups', () => {
    render(<><Eyebrow>Your workspace awaits</Eyebrow><Eyebrow tone="muted">Profit</Eyebrow></>);
    expect(screen.getByText('YOUR WORKSPACE AWAITS').className).toBe('text-xs font-medium text-accent');
    expect(screen.getByText('PROFIT').className).toBe('text-xs text-muted');
  });
});
