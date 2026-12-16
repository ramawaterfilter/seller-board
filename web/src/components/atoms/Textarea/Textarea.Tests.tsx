import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Textarea } from './Textarea.Component';

describe('atoms/Textarea', () => {
  it('renders a labelled multi-line field', () => {
    render(<Textarea aria-label="CSV content" mono defaultValue="sku" />);
    expect((screen.getByRole('textbox', { name: 'CSV content' }) as HTMLTextAreaElement).value).toBe('sku');
  });
});
