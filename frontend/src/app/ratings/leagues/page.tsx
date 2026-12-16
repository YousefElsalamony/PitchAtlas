import { apiGet } from "@/lib/api";
import type { LeagueHfaRow, LeagueInfo, RatingsSummaryResponse } from "@/lib/types";
import { fmtGoals, fmtInt, fmtSci } from "@/lib/format";
import { PageHero, StudioContainer } from "@/components/StudioUI";
import LeaguesDixonLab from "@/components/LeaguesDixonLab";

export const dynamic = "force-dynamic";

export default async function LeaguesRatingsPage() {
  const [hfaRes, leaguesRes, summaryRes] = await Promise.allSettled([
    apiGet<LeagueHfaRow[]>("/ratings/hfa"),
    apiGet<LeagueInfo[]>("/leagues"),
    apiGet<RatingsSummaryResponse>("/ratings/summary"),
  ]);

  const hfaRows = hfaRes.status === "fulfilled" ? hfaRes.value : [];
  const leagues = leaguesRes.status === "fulfilled" ? leaguesRes.value : [];
  const summary = summaryRes.status === "fulfilled" ? summaryRes.value : null;

  const sorted = [...hfaRows].sort((a, b) => b.hfa_goals_latest - a.hfa_goals_latest);
  const highest = sorted[0] ?? null;
  const lowest = sorted[sorted.length - 1] ?? null;

  return (
    <main className="pb-16">
      <PageHero
        title="Leagues & Dixon-Coles Lab"
        subtitle="Latest home-field advantage across 40 leagues alongside Dixon-Coles bivariate Poisson matrix verification and five-system rating benchmarks."
        kpis={[
          {
            label: "Leagues Audited",
            value: fmtInt(hfaRows.length),
            sub: `${fmtInt(summary?.dc_checks?.n_leagues)} Dixon-Coles models`,
          },
          {
            label: "Highest HFA",
            value: highest ? `+${fmtGoals(highest.hfa_goals_latest)}` : "\u2014",
            sub: highest ? `${highest.league_code} · ${highest.country}` : "\u2014",
            accent: "emerald",
          },
          {
            label: "Lowest HFA",
            value: lowest ? `+${fmtGoals(lowest.hfa_goals_latest)}` : "\u2014",
            sub: lowest ? `${lowest.league_code} · ${lowest.country}` : "\u2014",
            accent: "amber",
          },
          {
            label: "DC Max Sum Error",
            value: fmtSci(summary?.dc_checks?.max_abs_matrix_sum_error, 2),
            sub: `Min entry ${fmtSci(summary?.dc_checks?.min_matrix_entry, 2)}`,
            accent: "sky",
          },
        ]}
        tabs={[
          { label: "Global Club Ratings", href: "/ratings", badge: fmtInt(summary?.n_clubs ?? 1290) },
          { label: "Leagues & Dixon-Coles Lab", href: "/ratings/leagues", active: true, badge: fmtInt(hfaRows.length) },
        ]}
      />

      <StudioContainer>
        <LeaguesDixonLab hfaRows={hfaRows} leagues={leagues} summary={summary} />
      </StudioContainer>
    </main>
  );
}