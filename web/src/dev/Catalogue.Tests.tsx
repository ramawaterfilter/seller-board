import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, describe, expect, it } from 'vitest';
import { Catalogue } from './Catalogue';

afterEach(() => { cleanup(); delete document.documentElement.dataset.theme; });

describe('dev component catalogue', () => {
  it('renders every section, switches theme and passes axe', async () => {
    const { container } = render(<Catalogue />);
    for (const name of ['Colour tokens', 'Type scale', 'Spacing (multiples of --space-1)']) {
      expect(screen.getByRole('region', { name })).toBeTruthy();
    }
    fireEvent.click(screen.getByRole('button', { name: 'light' }));
    expect(document.documentElement.dataset.theme).toBe('light');
    expect(screen.getByRole('button', { name: 'light' }).getAttribute('aria-pressed')).toBe('true');
    const { violations } = await axe.run(container);
    expect(violations.map(v => v.id)).toEqual([]);
  });
});
