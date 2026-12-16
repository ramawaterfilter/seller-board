import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Checkbox } from './Checkbox.Component';

describe('atoms/Checkbox', () => {
  it('toggles through its label', () => {
    render(<Checkbox label="Include archived" />);
    const box = screen.getByRole('checkbox', { name: 'Include archived' }) as HTMLInputElement;
    fireEvent.click(screen.getByText('Include archived'));
    expect(box.checked).toBe(true);
  });
});
