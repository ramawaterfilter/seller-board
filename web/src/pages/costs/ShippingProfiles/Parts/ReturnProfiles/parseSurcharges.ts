/** "DE 150, FR 90" -> [{country, amount}] (validated again server-side). Amounts stay decimal strings. */
export function parseSurcharges(text: string) {
  return text.split(',').map(s => s.trim()).filter(Boolean)
    .map(s => { const [country, amount] = s.split(/\s+/); return { country, amount }; });
}
