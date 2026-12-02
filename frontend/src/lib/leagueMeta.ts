export interface LeagueVisualInfo {
  code: string;
  name: string;
  country: string;
  short: string;
  bg: string;
  accent: string;
  tier: number;
}

export const LEAGUE_VISUALS: Record<string, LeagueVisualInfo> = {
  E0: { code: "E0", name: "Premier League", country: "England", short: "EPL", bg: "#1A1A1A", accent: "#FFFFFF", tier: 1 },
  E1: { code: "E1", name: "EFL Championship", country: "England", short: "EFL1", bg: "#1A1A1A", accent: "#D9D9D9", tier: 2 },
  E2: { code: "E2", name: "EFL League One", country: "England", short: "EFL2", bg: "#1A1A1A", accent: "#9A9A9A", tier: 3 },
  E3: { code: "E3", name: "EFL League Two", country: "England", short: "EFL3", bg: "#1A1A1A", accent: "#9A9A9A", tier: 4 },
  EC: { code: "EC", name: "National League", country: "England", short: "NAT", bg: "#1A1A1A", accent: "#9A9A9A", tier: 5 },
  SP1: { code: "SP1", name: "La Liga", country: "Spain", short: "LIGA", bg: "#1A1A1A", accent: "#FFFFFF", tier: 1 },
  SP2: { code: "SP2", name: "La Liga 2", country: "Spain", short: "SEG", bg: "#1A1A1A", accent: "#D9D9D9", tier: 2 },
  D1: { code: "D1", name: "Bundesliga", country: "Germany", short: "BUN", bg: "#1A1A1A", accent: "#FFFFFF", tier: 1 },
  D2: { code: "D2", name: "2. Bundesliga", country: "Germany", short: "2BUN", bg: "#1A1A1A", accent: "#D9D9D9", tier: 2 },
  I1: { code: "I1", name: "Serie A", country: "Italy", short: "SERA", bg: "#1A1A1A", accent: "#FFFFFF", tier: 1 },
  I2: { code: "I2", name: "Serie B", country: "Italy", short: "SERB", bg: "#1A1A1A", accent: "#D9D9D9", tier: 2 },
  F1: { code: "F1", name: "Ligue 1", country: "France", short: "L1", bg: "#1A1A1A", accent: "#FFFFFF", tier: 1 },
  F2: { code: "F2", name: "Ligue 2", country: "France", short: "L2", bg: "#1A1A1A", accent: "#D9D9D9", tier: 2 },
  N1: { code: "N1", name: "Eredivisie", country: "Netherlands", short: "ERE", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  P1: { code: "P1", name: "Primeira Liga", country: "Portugal", short: "POR", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  B1: { code: "B1", name: "Belgian Pro League", country: "Belgium", short: "BEL", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  T1: { code: "T1", name: "Super Lig", country: "Turkey", short: "TUR", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  G1: { code: "G1", name: "Super League Greece", country: "Greece", short: "GRE", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  SC0: { code: "SC0", name: "Scottish Premiership", country: "Scotland", short: "SCO", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  SC1: { code: "SC1", name: "Scottish Championship", country: "Scotland", short: "SC1", bg: "#1A1A1A", accent: "#9A9A9A", tier: 2 },
  SC2: { code: "SC2", name: "Scottish League One", country: "Scotland", short: "SC2", bg: "#1A1A1A", accent: "#9A9A9A", tier: 3 },
  SC3: { code: "SC3", name: "Scottish League Two", country: "Scotland", short: "SC3", bg: "#1A1A1A", accent: "#9A9A9A", tier: 4 },
  ARG: { code: "ARG", name: "Liga Profesional", country: "Argentina", short: "ARG", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  AUT: { code: "AUT", name: "Austrian Bundesliga", country: "Austria", short: "AUT", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  BRA: { code: "BRA", name: "Brasileirao Serie A", country: "Brazil", short: "BRA", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  CHN: { code: "CHN", name: "Chinese Super League", country: "China", short: "CHN", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  DNK: { code: "DNK", name: "Danish Superliga", country: "Denmark", short: "DNK", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  FIN: { code: "FIN", name: "Veikkausliiga", country: "Finland", short: "FIN", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  IRL: { code: "IRL", name: "League of Ireland", country: "Ireland", short: "IRL", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  JPN: { code: "JPN", name: "J1 League", country: "Japan", short: "JPN", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  MEX: { code: "MEX", name: "Liga MX", country: "Mexico", short: "MEX", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  NOR: { code: "NOR", name: "Eliteserien", country: "Norway", short: "NOR", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  POL: { code: "POL", name: "Ekstraklasa", country: "Poland", short: "POL", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  ROU: { code: "ROU", name: "SuperLiga Romania", country: "Romania", short: "ROU", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  RUS: { code: "RUS", name: "Russian Premier League", country: "Russia", short: "RUS", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  SWE: { code: "SWE", name: "Allsvenskan", country: "Sweden", short: "SWE", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  SWZ: { code: "SWZ", name: "Swiss Super League", country: "Switzerland", short: "SWZ", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  USA: { code: "USA", name: "Major League Soccer", country: "United States", short: "MLS", bg: "#1A1A1A", accent: "#D9D9D9", tier: 1 },
  EGY: { code: "EGY", name: "Egyptian Premier League", country: "Egypt", short: "EPL-EG", bg: "#1A1A1A", accent: "#FFFFFF", tier: 1 },
  SAU: { code: "SAU", name: "Saudi Pro League", country: "Saudi Arabia", short: "SPL", bg: "#1A1A1A", accent: "#FFFFFF", tier: 1 },
};

export function getLeagueInfo(code?: string | null): LeagueVisualInfo {
  const k = (code || "").trim().toUpperCase();
  if (LEAGUE_VISUALS[k]) return LEAGUE_VISUALS[k];
  return {
    code: k || "INT",
    name: k || "League",
    country: k || "International",
    short: k.slice(0, 4) || "INT",
    bg: "#1A1A1A",
    accent: "#D9D9D9",
    tier: 1,
  };
}
