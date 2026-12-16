import { fireEvent, render, screen } from '@testing-library/react';
import axe from 'axe-core';
import { describe, expect, it } from 'vitest';
import { MorePopover } from './MorePopover.Component';

describe('molecules/MorePopover', () => {
  it('opens a labelled panel and closes on Esc and outside press', async () => {
    const { container } = render(<><MorePopover label="More · P&L"><p>Net sales</p></MorePopover><p>outside</p></>);
    const button = screen.getByRole('button', { name: 'More · P&L' });
    expect(button.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(button);
    expect(screen.getByRole('dialog', { name: 'More · P&L' }).textContent).toBe('Net sales');
    expect(button.getAttribute('aria-expanded')).toBe('true');
    expect((await axe.run(container)).violations.map(v => v.id)).toEqual([]);
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();
    fireEvent.click(button);
    fireEvent.mouseDown(screen.getByText('outside'));
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});
