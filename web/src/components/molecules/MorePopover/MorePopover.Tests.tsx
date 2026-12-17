import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, describe, expect, it } from 'vitest';
import { MorePopover } from './MorePopover.Component';

describe('molecules/MorePopover', () => {
  afterEach(cleanup);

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

  it('is never clipped by an overflow-hidden card: the panel renders at the top of the page', () => {
    render(<div data-testid="card" style={{ overflow: 'hidden', height: 40 }}>
      <MorePopover label="More · P&L"><button type="button">Inside</button></MorePopover></div>);
    fireEvent.click(screen.getByRole('button', { name: 'More · P&L' }));
    const dialog = screen.getByRole('dialog', { name: 'More · P&L' });
    expect(screen.getByTestId('card').contains(dialog)).toBe(false);
    expect(dialog.parentElement).toBe(document.body);
    fireEvent.mouseDown(screen.getByRole('button', { name: 'Inside' }));  // a press inside keeps it open
    expect(screen.getByRole('dialog', { name: 'More · P&L' })).toBeDefined();
    fireEvent.scroll(window);
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});
