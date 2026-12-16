import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { When } from './When.Component';

describe('atoms/When', () => {
  it('renders the instant in the given timezone, keeping the raw value', () => {
    const { container } = render(<When value="2026-12-16T00:30:00+00:00" tz="Asia/Kolkata" />);
    const time = container.querySelector('time')!;
    expect(time.getAttribute('dateTime')).toBe('2026-12-16T00:30:00+00:00');
    expect(time.textContent).toContain('6:00');
    expect(time.getAttribute('title')).toBe('2026-12-16T00:30:00+00:00 · Asia/Kolkata');
  });
  it('says "Not yet" for null and "Unavailable" for a malformed value', () => {
    render(<><When value={null} tz="UTC" /><When value="nope" tz="UTC" /></>);
    expect(screen.getByText('Not yet')).toBeTruthy();
    expect(screen.getByText('Unavailable')).toBeTruthy();
  });
});
