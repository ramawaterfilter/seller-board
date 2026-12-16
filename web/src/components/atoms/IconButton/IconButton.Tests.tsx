import { render, screen } from '@testing-library/react';
import { Trash2 } from 'lucide-react';
import { describe, expect, it } from 'vitest';
import { IconButton } from './IconButton.Component';

describe('atoms/IconButton', () => {
  it('exposes its label as the accessible name', () => {
    render(<IconButton label="Delete batch" icon={<Trash2 size={16} />} />);
    expect(screen.getByRole('button', { name: 'Delete batch' })).toBeTruthy();
  });
});
