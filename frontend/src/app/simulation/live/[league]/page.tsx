import Link from "next/link";
import { apiGet } from "@/lib/api";
import type { LeagueInfo, LiveSummaryResponse } from "@/lib/types";
import { asNum, asRecord, fmtDate, fmtInt, fmtPct } from "@/lib/format";
import { PageHero, StudioContainer } from "@/components/StudioUI";
import LeagueTwinDesk, { type ProjectedClubRow } from "@/components/LeagueTwinDesk";
import type { AtStakeFixture } from "@/components/LiveSimulationDesk";
import { LeagueBadge } from "@/components/SportsBadges";

export const dynamic = "force-dynamic";

async function fetchLeagueAtStake(code: string): Promise<AtStakeFixture[]> {
  const enc = encodeURIComponent(code);
  for (const path of [
    `/simulation/live/at-stake?league_code=${enc}`,
    `/simulation/live/at_stake?league_code=${enc}`,
    `/simulation/live/at-stake/${enc}`,
  ]) {
    try {
      const raw = await apiGet<unknown>(path);
      const arr = Array.isArray(raw)
        ? raw
        : Array.isArray(asRecord(raw)?.rows)
          ? (asRecord(raw)?.rows as unknown[])
          : Array.isArray(asRecord(raw)?.matches)
            ? (asRecord(raw)?.matches as unknown[])
            : [];
      const out: AtStakeFixture[] = [];
      for (const item of arr) {
        const r = asRecord(item);
        if (!r) continue;
        const rowLeague =
          typeof r.league_code === "string"
            ? r.league_code
            : typeof r.league === "string"
              ? r.league
              : code;
        if (rowLeague && rowLeague.toUpperCase() !== code.toUpperCase()) continue;
        const home_team =
          typeof r.home_team === "string"
            ? r.home_team
            : typeof r.home === "string"
              ? r.home
              : "";
        const away_team =
          typeof r.away_team === "string"
            ? r.away_team
            : typeof r.away === "string"
              ? r.away
              : "";
        if (!home_team && !away_team) continue;
        const prob_if_win = asNum(r.p_obj_if_win ?? r.prob_if_win ?? r.p_win ?? r.win_prob);
        const prob_if_draw = asNum(r.p_obj_if_draw ?? r.prob_if_draw ?? r.p_draw ?? r.draw_prob);
        const prob_if_loss = asNum(r.p_obj_if_loss ?? r.prob_if_loss ?? r.p_loss ?? r.loss_prob);
        const leverage =
          asNum(r.leverage ?? r.swing ?? r.prob_swing ?? r.at_stake) ??
          (prob_if_win != null && prob_if_loss != null
            ? Math.abs(prob_if_win - prob_if_loss)
            : 0);
        out.push({
          league_code: code,
          date:
            typeof r.date === "string"
              ? r.date
              : typeof r.match_date === "string"
                ? r.match_date
                : null,
          home_team,
          away_team,
          focus_team:
            typeof r.team === "string"
              ? r.team
              : typeof r.focus_team === "string"
                ? r.focus_team
                : home_team,
          objective:
            typeof r.objective === "string"
              ? r.objective
              : typeof r.target === "string"
                ? r.target
                : "title",
          prob_if_win,
          prob_if_draw,
          prob_if_loss,
          leverage,
        });
      }
      if (out.length > 0) return out;
    } catch {
      // Try next candidate
    }
  }
  return [];
}

export default async function LeagueLiveTwinPage({
  params,
}: {
  params: Promise<{ league: string }>;
}) {
  const { league } = await params;
  const code = decodeURIComponent(league).toUpperCase();

  const [summaryRes, leaguesRes, tableRaw, atStake] = await Promise.all([
    apiGet<LiveSummaryResponse>("/simulation/live").then(
      (v) => v,
      () => null
    ),
    apiGet<LeagueInfo[]>("/leagues").then(
      (v) => v,
      () => [] as LeagueInfo[]
    ),
    apiGet<unknown>(`/simulation/live/table/${encodeURIComponent(code)}`).then(
      (v) => v,
      () => []
    ),
    fetchLeagueAtStake(code),
  ]);

  const info = leaguesRes.find((l) => l.league_code === code) ?? null;
  const liveRow = summaryRes?.leagues?.find((l) => l.league_code === code) ?? null;
  const allLiveCodes = (summaryRes?.leagues ?? []).map((l) => l.league_code);

  const rawRows = Array.isArray(tableRaw) ? tableRaw : [];
  const table: ProjectedClubRow[] = rawRows
    .map((item): ProjectedClubRow | null => {
      const r = asRecord(item);
      if (!r || typeof r.team !== "string") return null;
      return {
        team: r.team,
        current_points: asNum(r.base_points ?? r.current_points ?? r.points ?? r.pts),
        points_sd: asNum(r.points_sd),
        base_gd: asNum(r.base_gd),
        played: asNum(r.played ?? r.matches_played),
        expected_points: asNum(r.expected_points ?? r.exp_points ?? r.mean_points) ?? 0,
        title_prob: asNum(r.title_prob ?? r.p_title) ?? 0,
        top_k_prob: asNum(r.top_k_prob ?? r.top4_prob ?? r.europe_prob ?? r.p_top_k),
        relegation_prob: asNum(r.relegation_prob ?? r.p_relegation),
        expected_rank: asNum(r.expected_rank ?? r.mean_rank),
      };
    })
    .filter((x): x is ProjectedClubRow => x !== null);

  return (
    <main className="pb-16">
      <PageHero
        title={`${info?.name ?? code} (${code})`}
        subtitle={`Live ${summaryRes?.season_label ?? "2026/27"} digital twin for ${info?.country ?? code}: 10,000 Monte Carlo completions updated as of ${fmtDate(liveRow?.as_of_date)}.`}
        actions={
          allLiveCodes.length > 0 ? (
            <div className="flex max-w-[540px] flex-wrap items-center justify-end gap-1 rounded-lg border border-border-subtle bg-surface p-1.5 font-mono text-[10.5px]">
              {allLiveCodes.map((c) => (
                <Link
                  key={c}
                  href={`/simulation/live/${c}`}
                  aria-current={c === code ? "page" : undefined}
                  className={`rounded-md px-1.5 py-0.5 font-semibold transition-colors ${
                    c === code
                      ? "bg-accent-emerald text-on-accent-emerald"
                      : "text-text-secondary hover:bg-elevated hover:text-text-primary"
                  }`}
                >
                  {c}
                </Link>
              ))}
            </div>
          ) : (
            <LeagueBadge code={code} showName />
          )
        }
        kpis={[
          {
            label: "Title Favourite",
            value: liveRow ? fmtPct(liveRow.title_favourite_prob) : "-",
            sub: liveRow?.title_favourite ?? "-",
            accent: "emerald",
          },
          {
            label: "Runner-Up",
            value: liveRow?.second_favourite_prob != null ? fmtPct(liveRow.second_favourite_prob) : "-",
            sub: liveRow?.second_favourite ?? "-",
            accent: "amber",
          },
          {
            label: "Progress",
            value: liveRow ? `${fmtInt(liveRow.played_matches)} played` : "-",
            sub: liveRow ? `${fmtInt(liveRow.n_remaining)} left` : "-",
            accent: "sky",
          },
          {
            label: "Clubs / At-Stake",
            value: `${fmtInt(table.length)} clubs`,
            sub: `${fmtInt(atStake.length)} leverage fixtures`,
          },
        ]}
        tabs={[
          { label: "All Live Twins", href: "/simulation/live" },
          { label: `${code} Twin`, href: `/simulation/live/${code}`, active: true },
          { label: "Historical Validation", href: "/simulation/historical" },
          { label: "Counterfactuals", href: "/simulation/counterfactuals" },
        ]}
      />

      <StudioContainer>
        <LeagueTwinDesk leagueCode={code} table={table} atStake={atStake} />
      </StudioContainer>
    </main>
  );
}