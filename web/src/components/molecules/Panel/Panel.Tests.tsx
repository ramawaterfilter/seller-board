import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Panel } from './Panel.Component';

describe('molecules/Panel', () => {
  it('is a named region with heading, actions, body and footer', () => {
    render(<Panel title="Import product costs" actions={<button type="button">Export</button>} footer="Rows match by SKU">body</Panel>);
    const region = screen.getByRole('region', { name: 'Import product costs' });
    expect(region.querySelector('h2')?.textContent).toBe('Import product costs');
    expect(screen.getByRole('button', { name: 'Export' })).toBeTruthy();
    expect(screen.getByText('Rows match by SKU').tagName).toBe('FOOTER');
  });
});
