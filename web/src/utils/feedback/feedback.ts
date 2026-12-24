/* Layer: utils > feedback. Purpose: Gmail compose link for the header Report bug button. The address
   comes from VITE_FEEDBACK_EMAIL at build time; without it the button is not rendered.
   Owner request 2026-12-24: open Gmail directly (a mailto: went to the OS mail handler, not Gmail).
   ponytail: a Gmail link instead of a feedback inbox; add a platform.feedback table when the team
   needs the history inside the app. */

export function feedbackHref(screen: string | null, path: string,
  email: string | undefined = import.meta.env.VITE_FEEDBACK_EMAIL as string | undefined): string | undefined {
  if (!email) return undefined;
  const subject = `RCI bug report · ${screen ?? path}`;
  const body = `Page: ${path}\nScreen: ${screen ?? '-'}\n\nWhat happened, what you expected, steps to reproduce:\n`;
  return `https://mail.google.com/mail/?view=cm&fs=1&to=${encodeURIComponent(email)}&su=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
}
