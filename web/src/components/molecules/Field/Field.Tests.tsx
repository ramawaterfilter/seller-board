import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Input } from '../../atoms/Input';
import { Field } from './Field.Component';

describe('molecules/Field', () => {
  it('labels the control and links hint and error', () => {
    render(<Field label="Unit cost" hint="GBP, 4 decimals" error="Required">{p => <Input {...p} />}</Field>);
    const input = screen.getByRole('textbox', { name: 'Unit cost' });
    expect(input.getAttribute('aria-invalid')).toBe('true');
    const described = input.getAttribute('aria-describedby')!.split(' ').map(id => document.getElementById(id)?.textContent);
    expect(described).toEqual(['GBP, 4 decimals', 'Required']);
  });
});
