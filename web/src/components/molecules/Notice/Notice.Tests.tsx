import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Notice } from './Notice.Component';

describe('molecules/Notice', () => {
  it('uses alert for danger and status otherwise', () => {
    render(<><Notice tone="danger">Import failed</Notice><Notice>Read only</Notice></>);
    expect(screen.getByRole('alert').textContent).toContain('Import failed');
    expect(screen.getByRole('status').textContent).toContain('Read only');
  });
});
