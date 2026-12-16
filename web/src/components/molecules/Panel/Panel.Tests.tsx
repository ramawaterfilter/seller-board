import { render, screen } from '@testing-library/react';
import { fireEvent } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { Panel } from './Panel.Component';

describe('molecules/Panel', () => {
  it('is a named region with heading, actions, body and footer', () => {
    render(<Panel title="Import product costs" actions={<button type="button">Export</button>} footer="Rows match by SKU">body</Panel>);
    const region = screen.getByRole('region', { name: 'Import product costs' });
    expect(region.querySelector('h2')?.textContent).toBe('Import product costs');
    expect(screen.getByRole('button', { name: 'Export' })).toBeTruthy();
    expect(screen.getByText('Rows match by SKU')).toBeTruthy();
  });
  it('renders as a named form when onSubmit is given', () => {
    const onSubmit = vi.fn((e: { preventDefault: () => void }) => e.preventDefault());
    render(<Panel title="Add profile" onSubmit={onSubmit}><button type="submit">Add</button></Panel>);
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    expect(screen.getByRole('form', { name: 'Add profile' })).toBeTruthy();
    expect(onSubmit).toHaveBeenCalledOnce();
    expect(screen.queryByRole('banner')).toBeNull();
  });
});
