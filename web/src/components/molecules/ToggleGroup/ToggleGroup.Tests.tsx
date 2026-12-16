import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ToggleGroup } from './ToggleGroup.Component';

describe('molecules/ToggleGroup', () => {
  it('marks the pressed option and reports a change', () => {
    const change = vi.fn();
    render(<ToggleGroup label="View" value="a" options={[['a', 'Alpha'], ['b', 'Beta']]} onChange={change} />);
    expect(screen.getByRole('group', { name: 'View' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Alpha' }).getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(screen.getByRole('button', { name: 'Beta' }));
    expect(change).toHaveBeenCalledWith('b');
  });
});
