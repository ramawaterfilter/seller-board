import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { EmptyState } from './EmptyState.Component';

describe('templates/EmptyState', () => {
  it('renders title, detail and action', () => {
    render(<EmptyState title="No feeds" detail="Point to a published CSV." action={<button type="button">Add feed</button>} />);
    expect(screen.getByText('No feeds')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Add feed' })).toBeTruthy();
  });
});
