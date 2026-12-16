import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Input } from './Input.Component';

describe('atoms/Input', () => {
  it('defaults to text and forwards attributes', () => {
    render(<Input aria-label="Store name" required aria-invalid="true" />);
    const input = screen.getByRole('textbox', { name: 'Store name' });
    expect(input.getAttribute('type')).toBe('text');
    expect(input.getAttribute('aria-invalid')).toBe('true');
  });
});
