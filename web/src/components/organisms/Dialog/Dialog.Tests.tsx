import { fireEvent, render, screen } from '@testing-library/react';
import axe from 'axe-core';
import { describe, expect, it, vi } from 'vitest';
import { Dialog } from './Dialog.Component';

describe('organisms/Dialog', () => {
  it('is a labelled modal that closes from its button and on Esc', async () => {
    const onClose = vi.fn();
    const { container, rerender } = render(<Dialog open title="Lineage" onClose={onClose}><p>detail</p></Dialog>);
    const dialog = screen.getByRole('dialog', { name: 'Lineage' });
    expect(dialog.getAttribute('aria-modal')).toBe('true');
    expect((await axe.run(container)).violations.map(v => v.id)).toEqual([]);
    fireEvent.click(screen.getByRole('button', { name: 'Close Lineage' }));
    fireEvent(dialog, new Event('cancel', { cancelable: true }));
    expect(onClose).toHaveBeenCalledTimes(2);
    rerender(<Dialog open={false} title="Lineage" onClose={onClose}><p>detail</p></Dialog>);
    expect(dialog.hasAttribute('open')).toBe(false);
  });
});
