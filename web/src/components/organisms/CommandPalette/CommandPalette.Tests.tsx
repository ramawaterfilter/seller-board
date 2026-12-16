import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { CommandPalette, searchScreens } from '.';

afterEach(cleanup);

describe('replica shell navigation (M1)', () => {
  it('search matches every word against id, title and register name', () => {
    expect(searchScreens('cogs')).toContain('SCR-021');
    expect(searchScreens('scr-124')).toEqual(['SCR-124']);
    expect(searchScreens('m13 collections')).toContain('SCR-125');
    expect(searchScreens('zzzz')).toEqual([]);
  });
});

describe('organisms/CommandPalette', () => {
  it('opens on Ctrl K, picks the first match on Enter and reports no match', () => {
    const onOpen = vi.fn(), onPick = vi.fn();
    render(<CommandPalette open onOpen={onOpen} onClose={() => undefined} onPick={onPick} />);
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
    expect(onOpen).toHaveBeenCalledOnce();
    const input = screen.getByRole('searchbox', { name: 'Search screens' });
    fireEvent.change(input, { target: { value: 'scr-124' } });
    expect(screen.getByRole('list', { name: '1 screens' })).toBeDefined();
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onPick).toHaveBeenCalledWith('SCR-124');
    fireEvent.change(input, { target: { value: 'zzzz' } });
    expect(screen.getByText('No screen matches “zzzz”.')).toBeDefined();
  });
});
