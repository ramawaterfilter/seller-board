/* Tile cartogram positions (column, row) and display names for ship-to regions (CALC-111).
   Equal tiles on an approximate geographic grid: no boundary files, nothing sent to a map
   service. Keys match the API: country-region (IN-KA, US-CA, GB-ENG) or a country (DE). */
type Tile = [col: number, row: number, name: string];
export interface Geo { label: string; tiles: Record<string, Tile> }

const t = (pairs: [string, number, number, string][]) =>
  Object.fromEntries(pairs.map(([k, c, r, n]) => [k, [c, r, n] as Tile]));

export const GEOS: Record<string, Geo> = {
  IN: { label: 'India · states', tiles: t([
    ['IN-JK', 3, 0, 'Jammu & Kashmir'], ['IN-LA', 4, 0, 'Ladakh'], ['IN-CH', 1, 1, 'Chandigarh'],
    ['IN-PB', 2, 1, 'Punjab'], ['IN-HP', 3, 1, 'Himachal Pradesh'], ['IN-UK', 4, 1, 'Uttarakhand'],
    ['IN-RJ', 1, 2, 'Rajasthan'], ['IN-HR', 2, 2, 'Haryana'], ['IN-DL', 3, 2, 'Delhi'], ['IN-UP', 4, 2, 'Uttar Pradesh'],
    ['IN-SK', 6, 2, 'Sikkim'], ['IN-AR', 8, 2, 'Arunachal Pradesh'], ['IN-GJ', 0, 3, 'Gujarat'], ['IN-MP', 2, 3, 'Madhya Pradesh'],
    ['IN-BR', 5, 3, 'Bihar'], ['IN-AS', 7, 3, 'Assam'], ['IN-NL', 8, 3, 'Nagaland'], ['IN-DH', 0, 4, 'Dadra & Nagar Haveli and Daman & Diu'],
    ['IN-MH', 1, 4, 'Maharashtra'], ['IN-CG', 3, 4, 'Chhattisgarh'], ['IN-JH', 4, 4, 'Jharkhand'], ['IN-WB', 5, 4, 'West Bengal'],
    ['IN-ML', 6, 4, 'Meghalaya'], ['IN-MN', 8, 4, 'Manipur'], ['IN-GA', 1, 5, 'Goa'], ['IN-TG', 2, 5, 'Telangana'],
    ['IN-OD', 4, 5, 'Odisha'], ['IN-TR', 6, 5, 'Tripura'], ['IN-MZ', 7, 5, 'Mizoram'], ['IN-KA', 1, 6, 'Karnataka'],
    ['IN-AP', 2, 6, 'Andhra Pradesh'], ['IN-LD', 0, 7, 'Lakshadweep'], ['IN-KL', 1, 7, 'Kerala'], ['IN-TN', 2, 7, 'Tamil Nadu'],
    ['IN-PY', 3, 7, 'Puducherry'], ['IN-AN', 5, 7, 'Andaman & Nicobar'],
  ]) },
  US: { label: 'United States · states', tiles: t([
    ['US-AK', 0, 0, 'Alaska'], ['US-ME', 10, 0, 'Maine'], ['US-VT', 9, 1, 'Vermont'], ['US-NH', 10, 1, 'New Hampshire'],
    ['US-WA', 0, 2, 'Washington'], ['US-ID', 1, 2, 'Idaho'], ['US-MT', 2, 2, 'Montana'], ['US-ND', 3, 2, 'North Dakota'],
    ['US-MN', 4, 2, 'Minnesota'], ['US-IL', 5, 2, 'Illinois'], ['US-WI', 6, 2, 'Wisconsin'], ['US-MI', 7, 2, 'Michigan'],
    ['US-NY', 8, 2, 'New York'], ['US-RI', 9, 2, 'Rhode Island'], ['US-MA', 10, 2, 'Massachusetts'],
    ['US-OR', 0, 3, 'Oregon'], ['US-NV', 1, 3, 'Nevada'], ['US-WY', 2, 3, 'Wyoming'], ['US-SD', 3, 3, 'South Dakota'],
    ['US-IA', 4, 3, 'Iowa'], ['US-IN', 5, 3, 'Indiana'], ['US-OH', 6, 3, 'Ohio'], ['US-PA', 7, 3, 'Pennsylvania'],
    ['US-NJ', 8, 3, 'New Jersey'], ['US-CT', 9, 3, 'Connecticut'], ['US-CA', 0, 4, 'California'], ['US-UT', 1, 4, 'Utah'],
    ['US-CO', 2, 4, 'Colorado'], ['US-NE', 3, 4, 'Nebraska'], ['US-MO', 4, 4, 'Missouri'], ['US-KY', 5, 4, 'Kentucky'],
    ['US-WV', 6, 4, 'West Virginia'], ['US-VA', 7, 4, 'Virginia'], ['US-MD', 8, 4, 'Maryland'], ['US-DE', 9, 4, 'Delaware'],
    ['US-AZ', 1, 5, 'Arizona'], ['US-NM', 2, 5, 'New Mexico'], ['US-KS', 3, 5, 'Kansas'], ['US-AR', 4, 5, 'Arkansas'],
    ['US-TN', 5, 5, 'Tennessee'], ['US-NC', 6, 5, 'North Carolina'], ['US-SC', 7, 5, 'South Carolina'],
    ['US-DC', 8, 5, 'District of Columbia'], ['US-OK', 3, 6, 'Oklahoma'], ['US-LA', 4, 6, 'Louisiana'],
    ['US-MS', 5, 6, 'Mississippi'], ['US-AL', 6, 6, 'Alabama'], ['US-GA', 7, 6, 'Georgia'], ['US-HI', 0, 7, 'Hawaii'],
    ['US-TX', 3, 7, 'Texas'], ['US-FL', 8, 7, 'Florida'],
  ]) },
  GB: { label: 'United Kingdom · nations', tiles: t([
    ['GB-SCT', 1, 0, 'Scotland'], ['GB-NIR', 0, 1, 'Northern Ireland'], ['GB-WLS', 1, 1, 'Wales'], ['GB-ENG', 2, 1, 'England'],
  ]) },
  EU: { label: 'Europe · countries', tiles: t([
    ['SE', 4, 0, 'Sweden'], ['FI', 5, 0, 'Finland'], ['EE', 6, 0, 'Estonia'], ['IE', 0, 1, 'Ireland'], ['DK', 3, 1, 'Denmark'],
    ['LV', 6, 1, 'Latvia'], ['NL', 2, 2, 'Netherlands'], ['DE', 3, 2, 'Germany'], ['PL', 4, 2, 'Poland'], ['LT', 5, 2, 'Lithuania'],
    ['BE', 2, 3, 'Belgium'], ['CZ', 3, 3, 'Czechia'], ['SK', 4, 3, 'Slovakia'], ['FR', 1, 4, 'France'], ['LU', 2, 4, 'Luxembourg'],
    ['AT', 3, 4, 'Austria'], ['HU', 4, 4, 'Hungary'], ['RO', 5, 4, 'Romania'], ['PT', 0, 5, 'Portugal'], ['ES', 1, 5, 'Spain'],
    ['IT', 2, 5, 'Italy'], ['SI', 3, 5, 'Slovenia'], ['HR', 4, 5, 'Croatia'], ['BG', 5, 5, 'Bulgaria'], ['MT', 2, 6, 'Malta'],
    ['GR', 5, 6, 'Greece'], ['CY', 6, 6, 'Cyprus'],
  ]) },
};

const COUNTRY_NAMES: Record<string, string> = { IN: 'India', US: 'United States', GB: 'United Kingdom' };

/** Which tile map a region key belongs to (null = table only). */
export function geoOf(key: string): string | null {
  if (key in GEOS.EU.tiles) return 'EU';
  const country = key.split('-')[0];
  return country in GEOS && key in GEOS[country].tiles ? country : null;
}

export function regionName(key: string): string {
  if (key === 'UNKNOWN') return 'Unknown destination';
  if (key === 'EXPORT') return 'Export';  // B2B exports: no Indian place of supply (CALC-111)
  const geo = geoOf(key);
  if (geo) return GEOS[geo].tiles[key][2];
  const [country, region] = key.split('-');
  const base = COUNTRY_NAMES[country] ?? GEOS.EU.tiles[country]?.[2] ?? country;
  return region ? `${base} · ${region}` : base;
}
