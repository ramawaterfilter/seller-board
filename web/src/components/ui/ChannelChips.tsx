/* Unified channel chips (visual parity U1). Values are the rule-13 lowercase
   channel enum; the All chip reports '' (every channel). */
const CHANNELS: { value: string; label: string }[] = [
  { value: '', label: 'All' },
  { value: 'amazon', label: 'Amazon' },
  { value: 'shopify', label: 'Shopify' },
  { value: 'b2b', label: 'B2B' },
  { value: 'walmart', label: 'Walmart' },
  { value: 'ebay', label: 'eBay' },
  { value: 'tiktok_shop', label: 'TikTok Shop' },
];

export function ChannelChips({ active, onSelect, channels }: {
  active: string; onSelect: (channel: string) => void; channels?: string[];
}) {
  const visible = channels
    ? CHANNELS.filter(chip => chip.value === '' || channels.includes(chip.value))
    : CHANNELS;
  return <div className="channel-chips" role="group" aria-label="Channel">
    {visible.map(chip => <button key={chip.value || 'all'} type="button"
      className={`chip${active === chip.value ? ' active' : ''}`}
      aria-pressed={active === chip.value}
      onClick={() => onSelect(chip.value)}>{chip.label}</button>)}
  </div>;
}
