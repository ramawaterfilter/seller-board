import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { RegionTileMap } from './RegionTileMap.Component';

describe('organisms/RegionTileMap', () => {
  it('names each tile, tints by heat and disables empty regions', () => {
    const select = vi.fn();
    render(<RegionTileMap selected="KA" onSelect={select} tiles={[
      { key: 'KA', col: 0, row: 0, code: 'KA', label: 'Karnataka: 10.0000 INR', heat: { level: 4, negative: false } },
      { key: 'TN', col: 1, row: 0, code: 'TN', label: 'Tamil Nadu: -5.0000 INR', heat: { level: 2, negative: true } },
      { key: 'KL', col: 0, row: 1, code: 'KL', label: 'Kerala: no matching records', heat: 'empty' },
    ]} />);
    const ka = screen.getByRole('button', { name: 'Karnataka: 10.0000 INR' });
    expect(ka.getAttribute('data-heat')).toBe('4');
    expect(ka.getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByRole('button', { name: /Tamil Nadu/ }).getAttribute('data-heat')).toBe('neg-2');
    expect((screen.getByRole('button', { name: /Kerala/ }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: /Tamil Nadu/ }));
    expect(select).toHaveBeenCalledWith('TN');
  });
});
