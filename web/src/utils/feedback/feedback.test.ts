import { describe, expect, it } from 'vitest';
import { feedbackHref } from '.';

describe('utils/feedback', () => {
  it('builds a mailto link with the page and screen prefilled', () => {
    const href = feedbackHref('SCR-013', '/profit/pnl', 'feedback@example.test');
    expect(href).toBe('mailto:feedback@example.test?subject=RCI%20feedback%20%C2%B7%20SCR-013'
      + '&body=Page%3A%20%2Fprofit%2Fpnl%0AScreen%3A%20SCR-013%0A%0AWhat%20happened%20%2F%20what%20should%20improve%3A%0A');
  });
  it('falls back to the path when the route has no screen and hides without an address', () => {
    expect(feedbackHref(null, '/x', 'feedback@example.test')).toContain('subject=RCI%20feedback%20%C2%B7%20%2Fx');
    expect(feedbackHref('SCR-013', '/x', undefined)).toBeUndefined();
    expect(feedbackHref('SCR-013', '/x', '')).toBeUndefined();
  });
});
