export interface LeagueGeo {
  code: string;
  country: string;
  continent: string;
  tier: number;
  lat: number;
  lng: number;
}

const CENTROIDS: Record<string, [number, number]> = {
  England: [52.3555, -1.1743],
  Scotland: [56.4907, -4.2026],
  Germany: [51.1657, 10.4515],
  Italy: [41.8719, 12.5674],
  Spain: [40.4637, -3.7492],
  France: [46.2276, 2.2137],
  Netherlands: [52.1326, 5.2913],
  Belgium: [50.5039, 4.4699],
  Portugal: [39.3999, -8.2245],
  Turkey: [38.9637, 35.2433],
  Greece: [39.0742, 21.8243],
  Argentina: [-38.4161, -63.6167],
  Austria: [47.5162, 14.5501],
  Brazil: [-14.235, -51.9253],
  China: [35.8617, 104.1954],
  Denmark: [56.2639, 9.5018],
  Finland: [61.9241, 25.7482],
  Ireland: [53.1424, -7.6921],
  Japan: [36.2048, 138.2529],
  Mexico: [23.6345, -102.5528],
  Norway: [60.472, 8.4689],
  Poland: [51.9194, 19.1451],
  Romania: [45.9432, 24.9668],
  Russia: [61.524, 105.3188],
  Sweden: [60.1282, 18.6435],
  Switzerland: [46.8182, 8.2275],
  USA: [37.0902, -95.7129],
};

export const CONTINENT_COLORS: Record<string, string> = {
  Europe: "#0072B2",
  "South America": "#D55E00",
  Asia: "#009E73",
  "North America": "#CC79A7",
};

const TIER_OFFSETS = [
  [0, 0],
  [0.6, 0.6],
  [-0.6, 0.6],
  [0.6, -0.6],
  [-0.6, -0.6],
];

export function geoFor(code: string, country: string, continent: string, tier: number, indexInCountry: number): { lat: number; lng: number } {
  const [lat, lng] = CENTROIDS[country] ?? [0, 0];
  const off = TIER_OFFSETS[indexInCountry % TIER_OFFSETS.length];
  const scale = 0.4 + tier * 0.05;
  return { lat: lat + off[0] * scale, lng: lng + off[1] * scale };
}

export function buildLeagueGeo(leagues: { league_code: string; country: string; continent: string; tier: number }[]): LeagueGeo[] {
  const byCountry: Record<string, number> = {};
  return leagues.map((l) => {
    const idx = byCountry[l.country] ?? 0;
    byCountry[l.country] = idx + 1;
    const { lat, lng } = geoFor(l.league_code, l.country, l.continent, l.tier, idx);
    return { code: l.league_code, country: l.country, continent: l.continent, tier: l.tier, lat, lng };
  });
}