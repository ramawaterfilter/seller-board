import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Brand } from './Brand.Component';

describe('atoms/Brand', () => {
  it('renders the wordmark with a decorative mark and a sentence-case sub-label', () => {
    const { container, getByText } = render(<Brand />);
    expect(container.textContent).toContain('rama');
    expect(getByText('commerce intelligence').className).not.toContain('uppercase');
    expect(container.querySelector('[aria-hidden="true"] svg')).toBeTruthy();
  });
});
