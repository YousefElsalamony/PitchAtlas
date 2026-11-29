export interface LeagueCoords {
  lat: number;
  lon: number;
  city: string;
  iso2: string;
}

export const LEAGUE_COORDS: Record<string, LeagueCoords> = {
  E0: { lat: 51.51, lon: -0.13, city: "London", iso2: "gb-eng" },
  E1: { lat: 52.48, lon: -1.89, city: "Birmingham", iso2: "gb-eng" },
  E2: { lat: 53.48, lon: -2.24, city: "Manchester", iso2: "gb-eng" },
  E3: { lat: 53.80, lon: -1.55, city: "Leeds", iso2: "gb-eng" },
  EC: { lat: 52.95, lon: -1.15, city: "Nottingham", iso2: "gb-eng" },

  SC0: { lat: 55.86, lon: -4.25, city: "Glasgow", iso2: "gb-sct" },
  SC1: { lat: 55.95, lon: -3.19, city: "Edinburgh", iso2: "gb-sct" },
  SC2: { lat: 56.46, lon: -2.97, city: "Dundee", iso2: "gb-sct" },
  SC3: { lat: 57.15, lon: -2.09, city: "Aberdeen", iso2: "gb-sct" },

  D1: { lat: 48.14, lon: 11.58, city: "Munich", iso2: "de" },
  D2: { lat: 52.52, lon: 13.40, city: "Berlin", iso2: "de" },

  I1: { lat: 45.46, lon: 9.19, city: "Milan", iso2: "it" },
  I2: { lat: 41.90, lon: 12.50, city: "Rome", iso2: "it" },

  SP1: { lat: 40.42, lon: -3.70, city: "Madrid", iso2: "es" },
  SP2: { lat: 41.39, lon: 2.17, city: "Barcelona", iso2: "es" },

  F1: { lat: 48.86, lon: 2.35, city: "Paris", iso2: "fr" },
  F2: { lat: 45.76, lon: 4.84, city: "Lyon", iso2: "fr" },

  B1: { lat: 50.85, lon: 4.35, city: "Brussels", iso2: "be" },
  N1: { lat: 52.37, lon: 4.90, city: "Amsterdam", iso2: "nl" },
  P1: { lat: 38.72, lon: -9.14, city: "Lisbon", iso2: "pt" },
  T1: { lat: 41.01, lon: 28.98, city: "Istanbul", iso2: "tr" },
  G1: { lat: 37.98, lon: 23.73, city: "Athens", iso2: "gr" },

  AUT: { lat: 48.21, lon: 16.37, city: "Vienna", iso2: "at" },
  DNK: { lat: 55.68, lon: 12.57, city: "Copenhagen", iso2: "dk" },
  FIN: { lat: 60.17, lon: 24.94, city: "Helsinki", iso2: "fi" },
  IRL: { lat: 53.35, lon: -6.26, city: "Dublin", iso2: "ie" },
  NOR: { lat: 59.91, lon: 10.75, city: "Oslo", iso2: "no" },
  POL: { lat: 52.23, lon: 21.01, city: "Warsaw", iso2: "pl" },
  ROU: { lat: 44.43, lon: 26.10, city: "Bucharest", iso2: "ro" },
  RUS: { lat: 55.76, lon: 37.62, city: "Moscow", iso2: "ru" },
  SWE: { lat: 59.33, lon: 18.07, city: "Stockholm", iso2: "se" },
  SWZ: { lat: 47.37, lon: 8.54, city: "Zurich", iso2: "ch" },

  ARG: { lat: -34.60, lon: -58.38, city: "Buenos Aires", iso2: "ar" },
  BRA: { lat: -23.55, lon: -46.63, city: "Sao Paulo", iso2: "br" },
  MEX: { lat: 19.43, lon: -99.13, city: "Mexico City", iso2: "mx" },
  USA: { lat: 40.71, lon: -74.01, city: "New York", iso2: "us" },
  JPN: { lat: 35.68, lon: 139.65, city: "Tokyo", iso2: "jp" },
  CHN: { lat: 31.23, lon: 121.47, city: "Shanghai", iso2: "cn" },

  EGY: { lat: 30.04, lon: 31.24, city: "Cairo", iso2: "eg" },
  SAU: { lat: 24.71, lon: 46.68, city: "Riyadh", iso2: "sa" },
};

const COUNTRY_TO_ATLAS: Record<string, string> = {
  England: "United Kingdom",
  Scotland: "United Kingdom",
  USA: "United States of America",
  "United States": "United States of America",
  Russia: "Russia",
  Turkey: "Turkey",
  Turkiye: "Turkey",
  "Czech Republic": "Czechia",
  "Republic of Ireland": "Ireland",
  Egypt: "Egypt",
  "Saudi Arabia": "Saudi Arabia",
};

export function toAtlasCountryName(country: string): string {
  return COUNTRY_TO_ATLAS[country] ?? country;
}

export function getFlagUrl(iso2?: string | null): string | null {
  if (!iso2) return null;
  return `https://flagcdn.com/w40/${iso2.toLowerCase()}.png`;
}
