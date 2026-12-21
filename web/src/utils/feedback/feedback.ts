/* Layer: utils > feedback. Purpose: mailto: link for the header Feedback button. The address comes
   from VITE_FEEDBACK_EMAIL at build time; without it the button is not rendered.
   ponytail: a mail link instead of a feedback inbox; add a platform.feedback table when the team
   needs the history inside the app. */

export function feedbackHref(screen: string | null, path: string,
  email: string | undefined = import.meta.env.VITE_FEEDBACK_EMAIL as string | undefined): string | undefined {
  if (!email) return undefined;
  const subject = `RCI feedback · ${screen ?? path}`;
  const body = `Page: ${path}\nScreen: ${screen ?? '-'}\n\nWhat happened / what should improve:\n`;
  return `mailto:${email}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
}
