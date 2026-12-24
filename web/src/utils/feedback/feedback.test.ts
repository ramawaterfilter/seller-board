import { describe, expect, it } from 'vitest';
import { feedbackHref } from '.';

describe('utils/feedback', () => {
  it('builds a Gmail compose link with the page and screen prefilled', () => {
    const href = feedbackHref('SCR-013', '/profit/pnl', 'feedback@example.test');
    expect(href).toBe('https://mail.google.com/mail/?view=cm&fs=1&to=feedback%40example.test&su=RCI%20bug%20report%20%C2%B7%20SCR-013'
      + '&body=Page%3A%20%2Fprofit%2Fpnl%0AScreen%3A%20SCR-013%0A%0AWhat%20happened%2C%20what%20you%20expected%2C%20steps%20to%20reproduce%3A%0A');
  });
  it('falls back to the path when the route has no screen and hides without an address', () => {
    expect(feedbackHref(null, '/x', 'feedback@example.test')).toContain('su=RCI%20bug%20report%20%C2%B7%20%2Fx');
    expect(feedbackHref('SCR-013', '/x', undefined)).toBeUndefined();
    expect(feedbackHref('SCR-013', '/x', '')).toBeUndefined();
  });
});
