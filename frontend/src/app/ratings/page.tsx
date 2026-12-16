import { Suspense } from "react";
import { fetchFirstJson, extractRows } from "@/lib/extract";
import { asNum, fmtInt, fmtNum } from "@/lib/format";
import { PageHero, StudioContainer } from "@/components/StudioUI";
import RatingsExplorer, { type ClubRatingRow } from "@/components/RatingsExplorer";

export const dynamic = "force-dynamic";

type RowObj = Record<string, unknown>;

export default async function RatingsPage() {
  const payload = await fetchFirstJson(["/ratings/top?limit=1290"]);
  const rawRows: RowObj[] = extractRows(payload, ["clubs", "items", "rows", "ratings"]);

  const clubs: ClubRatingRow[] = rawRows
    .map((r, idx) => ({
      rank: asNum(r.rank) ?? asNum(r.world_rank) ?? idx + 1,
      team: String(r.team_name ?? r.team ?? r.club ?? r.name ?? ""),
      league_code: String(r.last_league ?? r.league_code ?? r.league ?? "").toUpperCase(),
      elo: asNum(r.elo) ?? asNum(r.rating) ?? 1500,
      n_matches: asNum(r.n_matches) ?? asNum(r.matches_played) ?? asNum(r.matches),
      last_match_date:
        typeof r.last_match_date === "string"
          ? r.last_match_date
          : typeof r.as_of_date === "string"
            ? r.as_of_date
            : null,
    }))
    .filter((c) => c.team.length > 0)
    .sort((a, b) => b.elo - a.elo)
    .map((c, idx) => ({ ...c, rank: idx + 1 }));

  const top1 = clubs[0];
  const top2 = clubs[1];
  const leaguesCount = new Set(clubs.map((c) => c.league_code).filter(Boolean)).size;

  return (
    <main className="pb-16">
      <PageHero
        title="Dynamic Ratings & Rankings"
        subtitle="Global pure-football Elo power rankings across 40 leagues with an interactive Head-to-Head Matchup Simulator."
        kpis={[
          {
            label: "Active Clubs Rated",
            value: fmtInt(clubs.length),
            sub: `Across ${fmtInt(leaguesCount || 38)} leagues`,
          },
          {
            label: "#1 Global Club",
            value: top1 ? top1.team : "-",
            sub: top1 ? `${top1.league_code} · Elo ${fmtNum(top1.elo, 1)}` : "",
            accent: "emerald",
          },
          {
            label: "#2 Global Club",
            value: top2 ? top2.team : "-",
            sub: top2 ? `${top2.league_code} · Elo ${fmtNum(top2.elo, 1)}` : "",
            accent: "sky",
          },
          {
            label: "Engine Paradigm",
            value: "Pure Football",
            sub: "Results-only features",
            accent: "amber",
          },
        ]}
        tabs={[
          { label: "Club Ratings & H2H", href: "/ratings", active: true },
          { label: "League Strength Index", href: "/ratings/leagues" },
        ]}
      />

      <StudioContainer>
        <Suspense fallback={<div className="studio-card p-6 text-xs text-[var(--pa-muted)]">Loading ratings...</div>}>
          <RatingsExplorer clubs={clubs} />
        </Suspense>
      </StudioContainer>
    </main>
  );
}