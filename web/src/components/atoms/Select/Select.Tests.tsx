import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Select } from './Select.Component';

describe('atoms/Select', () => {
  it('renders options under its accessible name', () => {
    render(<Select aria-label="Channel" defaultValue="b"><option value="a">A</option><option value="b">B</option></Select>);
    expect((screen.getByRole('combobox', { name: 'Channel' }) as HTMLSelectElement).value).toBe('b');
  });
});
