/** Display names of ws.channel codes (one map for every screen; unknown codes show as-is). */
export const CHANNEL_LABELS: Record<string, string> = {
  amazon: 'Amazon', shopify: 'Shopify', b2b: 'B2B', walmart: 'Walmart', ebay: 'eBay',
  tiktok_shop: 'TikTok Shop', other: 'Other',
};

export const channelLabel = (code: string) => CHANNEL_LABELS[code] ?? code;
