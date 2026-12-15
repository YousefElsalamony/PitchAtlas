import { apiGet } from "@/lib/api";
import type { LeagueHfaRow, LeagueInfo } from "@/lib/types";
import ObservatoryMap from "@/components/ObservatoryMap";
import ObservatoryQuantDock, { type AtStakeItem } from "@/components/ObservatoryQuantDock";

export const dynamic = "force-dynamic";

function parseAtStake(raw: unknown): AtStakeItem[] {
  if (!Array.isArray(raw)) return [];
  const out: AtStakeItem[] = [];
  for (const item of raw) {
    if (!item || typeof item !== "object") continue;
    const r = item as Record<string, unknown>;
    const league_code = String(r.league_code ?? r.league ?? "").toUpperCase();
    const home_team = String(r.home_team ?? r.home ?? r.team ?? "");
    const away_team = String(r.away_team ?? r.away ?? r.opponent ?? "");
    const lev = Number(r.leverage ?? r.swing ?? r.prob_swing ?? r.importance ?? r.at_stake ?? 0);
    if (!league_code || (!home_team && !away_team)) continue;
    out.push({
      league_code,
      date: typeof r.date === "string" ? r.date : typeof r.match_date === "string" ? r.match_date : null,
      home_team: home_team || "Home",
      away_team: away_team || "Away",
      objective: typeof r.objective === "string" ? r.objective : "title",
      leverage: Number.isFinite(lev) ? lev : 0,
      team: typeof r.team === "string" ? r.team : null,
      swing_pct: Number.isFinite(lev) ? (lev > 1 ? lev : lev * 100) : 0,
    });
  }
  return out.sort((a, b) => b.leverage - a.leverage);
}

export default async function ObservatoryPage() {
  const [leaguesRes, hfaRes, stakeRes] = await Promise.allSettled([
    apiGet<LeagueInfo[]>("/leagues"),
    apiGet<LeagueHfaRow[]>("/ratings/hfa"),
    apiGet<unknown[]>("/simulation/live/at-stake?limit=60"),
  ]);

  const leagues = leaguesRes.status === "fulfilled" ? leaguesRes.value : [];
  const hfaRows = hfaRes.status === "fulfilled" ? hfaRes.value : [];
  const atStake = stakeRes.status === "fulfilled" ? parseAtStake(stakeRes.value) : [];

  return (
    <main className="bg-canvas">
      <ObservatoryMap leagues={leagues} hfaRows={hfaRows} />
      <ObservatoryQuantDock leagues={leagues} hfaRows={hfaRows} atStake={atStake} />
    </main>
  );
}
