import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { AuthLayout } from '.';

afterEach(cleanup);
const heading = { eyebrow: 'EYEBROW', title: 'Card title', lead: 'Lead text' };

describe('templates/AuthLayout', () => {
  it('with an intro: h1 in the brand column, the card is a section named by its h2', () => {
    render(<AuthLayout intro={{ eyebrow: 'INTRO', title: 'Know where', accent: 'it comes from.', lead: 'Lead',
      tags: ['Amazon'], footnote: 'Private' }} heading={heading} secondary={<p>help</p>}
    footer={{ title: 'Footer', detail: 'Detail' }} actions={<button type="button">act</button>}><p>form</p></AuthLayout>);
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Know whereit comes from.');
    expect(screen.getByRole('region', { name: 'Card title' }).textContent).toContain('form');
    expect(screen.getByRole('heading', { level: 2, name: 'Card title' })).toBeDefined();
    expect(screen.getByText('help')).toBeDefined();
    expect(screen.getByText('Detail')).toBeDefined();
    expect(screen.getByRole('button', { name: 'act' })).toBeDefined();
  });

  it('without an intro: one column, the heading is h1, main can be busy', () => {
    render(<AuthLayout heading={heading} busy><p>list</p></AuthLayout>);
    expect(screen.getByRole('heading', { level: 1, name: 'Card title' })).toBeDefined();
    expect(screen.getByRole('main').getAttribute('aria-busy')).toBe('true');
    expect(screen.queryByRole('contentinfo')).toBeNull();
  });
});
