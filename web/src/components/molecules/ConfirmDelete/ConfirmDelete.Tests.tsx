import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ConfirmDelete } from './ConfirmDelete.Component';

describe('molecules/ConfirmDelete', () => {
  it('deletes only after confirmation and can cancel', () => {
    const onConfirm = vi.fn();
    render(<ConfirmDelete name="Royal Mail profile" onConfirm={onConfirm} />);
    fireEvent.click(screen.getByRole('button', { name: 'Delete Royal Mail profile' }));
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(onConfirm).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Delete Royal Mail profile' }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm delete' }));
    expect(onConfirm).toHaveBeenCalledOnce();
  });
});
