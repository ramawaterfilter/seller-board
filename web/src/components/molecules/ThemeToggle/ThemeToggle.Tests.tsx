import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ThemeToggle } from './ThemeToggle.Component';

describe('molecules/ThemeToggle', () => {
  it('names the theme it switches to and calls toggle', () => {
    const toggle = vi.fn();
    const { rerender } = render(<ThemeToggle theme="dark" toggle={toggle} />);
    fireEvent.click(screen.getByRole('button', { name: 'Switch to light theme' }));
    expect(toggle).toHaveBeenCalledOnce();
    rerender(<ThemeToggle theme="light" toggle={toggle} />);
    expect(screen.getByRole('button', { name: 'Switch to dark theme' })).toBeTruthy();
  });
});
