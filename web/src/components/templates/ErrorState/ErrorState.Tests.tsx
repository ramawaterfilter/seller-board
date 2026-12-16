import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ErrorState } from './ErrorState.Component';

describe('templates/ErrorState', () => {
  it('announces the message and retries', () => {
    const retry = vi.fn();
    render(<ErrorState message="Could not load costs." retry={retry} />);
    expect(screen.getByRole('alert').textContent).toContain('Could not load costs.');
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(retry).toHaveBeenCalledOnce();
  });
});
