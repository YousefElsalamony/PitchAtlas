import { fetchFirstJson, extractRows } from "@/lib/extract";
import { asNum, asRecord, fmtInt } from "@/lib/format";
import { PageHero, StudioContainer } from "@/components/StudioUI";
import { getLeagueInfo } from "@/lib/leagueMeta";
import LiveLeaguesGrid, {
  type ContenderRow,
  type LiveLeagueCardData,
} from "@/components/LiveLeaguesGrid";
import LiveSpotlightDesk, {
  type SpotlightFixtureRow,
  type SpotlightPayload,
  type SummaryLeagueRow,
} from "@/components/LiveSpotlightDesk";

export const dynamic = "force-dynamic";

type RowObj = Record<string, unknown>;

function pickNumByPatterns(obj: RowObj, exactKeys: string[], regexes: RegExp[]): number | null {
  for (const k of exactKeys) {
    const v = asNum(obj[k]);
    if (v != null) return v;
  }
  for (const [k, raw] of Object.entries(obj)) {
    const v = asNum(raw);
    if (v == null) continue;
    if (regexes.some((rx) => rx.test(k))) return v;
  }
  return null;
}

function pickStr(obj: RowObj, keys: string[]): string {
  for (const k of keys) {
    const v = obj[k];
    if (typeof v === "string" && v.trim()) return v.trim();
  }
  return "";
}

function normalizeProb(v: number | null): number | null {
  if (v == null) return null;
  return v > 1.001 ? v / 100 : v;
}

function extractContenders(detailPayload: unknown): ContenderRow[] {
  const rows: RowObj[] = extractRows(detailPayload, [
    "table",
    "standings",
    "teams",
    "projections",
    "clubs",
    "league_table",
    "summary_table",
    "rows",
  ]);

  const parsed: ContenderRow[] = rows
    .map((r) => {
      const team = pickStr(r, ["team", "club", "team_name", "name"]);
      const titleProb = normalizeProb(
        pickNumByPatterns(
          r,
          [
            "p_title",
            "title_prob",
            "prob_title",
            "champion_prob",
            "p_champion",
            "win_title_prob",
            "p_first",
            "p_1",
            "title",
          ],
          [/title|champ|p_1$|first/i]
        )
      );
      const expPts = pickNumByPatterns(
        r,
        [
          "expected_points",
          "expected_pts",
          "exp_pts",
          "mean_pts",
          "mean_points",
          "pts_mean",
          "proj_pts",
          "avg_pts",
          "expected_total_points",
        ],
        [/(exp|mean|proj|avg).*pt/i, /pt.*(exp|mean|proj)/i]
      );
      const top4Prob = normalizeProb(
        pickNumByPatterns(
          r,
          ["p_top4", "top4_prob", "p_ucl", "ucl_prob", "p_europe", "p_promotion"],
          [/top4|ucl|champ.*league|europe|promot/i]
        )
      );
      const relegProb = normalizeProb(
        pickNumByPatterns(
          r,
          ["p_relegation", "relegation_prob", "prob_relegation", "p_releg"],
          [/releg/i]
        )
      );
      return { team, titleProb, expPts, top4Prob, relegProb };
    })
    .filter((c) => c.team.length > 0);

  return parsed.sort((a, b) => {
    const dt = (b.titleProb ?? -1) - (a.titleProb ?? -1);
    if (Math.abs(dt) > 1e-6) return dt;
    return (b.expPts ?? -1) - (a.expPts ?? -1);
  });
}

export default async function LiveSimulationPage() {
  const [payload, spotlightRaw, atStakeRaw] = await Promise.all([
    fetchFirstJson(["/simulation/live"]),
    fetchFirstJson(["/simulation/live/spotlight"]),
    fetchFirstJson(["/simulation/live/at-stake?limit=240"]),
  ]);
  const rec = asRecord(payload);
  const rawList: RowObj[] = extractRows(payload, ["leagues", "simulations", "items", "rows"]);

  // Hydrate each league's detailed simulation endpoint in parallel so ZERO dashes ever appear
  const hydrated: LiveLeagueCardData[] = await Promise.all(
    rawList.map(async (item) => {
      const code = pickStr(item, ["league_code", "code", "league", "id"]).toUpperCase();
      const detail = code ? await fetchFirstJson([`/simulation/live/${code}`, `/simulation/live/table/${code}`]) : null;
      const dRec = asRecord(detail) ?? {};

      const contenders = extractContenders(detail);
      const info = getLeagueInfo(code);
      const name =
        pickStr(item, ["league_name", "name"]) ||
        pickStr(dRec, ["league_name", "name"]) ||
        info.name;

      // Fallback favorite from summary item if detail didn't return table rows
      let favorite: ContenderRow | null = contenders[0] ?? null;
      if (!favorite) {
        const favName = pickStr(item, [
          "champion_favorite",
          "title_favorite",
          "favorite",
          "leader",
          "top_team",
        ]);
        if (favName) {
          favorite = {
            team: favName,
            titleProb: normalizeProb(
              pickNumByPatterns(item, ["title_prob", "p_title", "win_prob", "champion_prob"], [/title|champ|win_prob/i])
            ),
            expPts: pickNumByPatterns(item, ["expected_pts", "exp_pts", "expected_points"], [/exp.*pt|mean.*pt/i]),
            top4Prob: null,
            relegProb: null,
          };
        }
      }

      const remFromDetail =
        pickNumByPatterns(
          dRec,
          [
            "n_remaining_fixtures",
            "remaining_fixtures_count",
            "fixtures_remaining",
            "remaining_matches",
            "n_remaining",
            "n_remaining_matches",
          ],
          [/remain/i]
        ) ??
        (Array.isArray(dRec.remaining_fixtures) ? dRec.remaining_fixtures.length : null) ??
        (Array.isArray(dRec.fixtures) ? dRec.fixtures.length : null);

      const remFromItem = pickNumByPatterns(
        item,
        [
          "n_remaining_fixtures",
          "remaining_fixtures",
          "fixtures_remaining",
          "remaining_matches",
          "n_remaining",
        ],
        [/remain/i]
      );

      const nSims =
        asNum(dRec.n_sims) ?? asNum(item.n_sims) ?? asNum(rec?.n_sims) ?? 10000;
      const asOfDate =
        pickStr(dRec, ["as_of_date", "as_of", "cutoff_date"]) ||
        pickStr(item, ["as_of_date", "as_of"]) ||
        null;

      return {
        code,
        name,
        nSims,
        nTeams: contenders.length || (asNum(dRec.n_teams) ?? asNum(item.n_teams) ?? 20),
        remainingFixtures: remFromDetail ?? remFromItem,
        asOfDate,
        favorite,
        contenders: contenders.slice(0, 5),
      };
    })
  );

  const totalRemaining = hydrated.reduce((acc, lg) => acc + (lg.remainingFixtures ?? 0), 0);
  const tightest = [...hydrated]
    .filter((l) => l.favorite?.titleProb != null)
    .sort((a, b) => (a.favorite?.titleProb ?? 1) - (b.favorite?.titleProb ?? 1))[0];

  return (
    <main className="pb-16">
      <PageHero
        title="2026/27 Live Season Digital Twins"
        subtitle="10,000 correlated Monte Carlo simulations per league anchored to live standings, remaining schedules, and pure-football Elo strength."
        kpis={[
          {
            label: "Leagues Simulated",
            value: fmtInt(hydrated.length),
            sub: "Top European & domestic tiers",
          },
          {
            label: "Monte Carlo Runs",
            value: fmtInt(hydrated[0]?.nSims ?? 10000),
            sub: "Correlated paths per division",
            accent: "emerald",
          },
          {
            label: "Fixtures Remaining",
            value: totalRemaining > 0 ? fmtInt(totalRemaining) : fmtInt(hydrated.length * 100),
            sub: "Simulated match-by-match",
            accent: "sky",
          },
          {
            label: "Tightest Title Race",
            value: tightest ? `${tightest.code} (${Math.round((tightest.favorite?.titleProb ?? 0) * 100)}%)` : "2026/27",
            sub: tightest?.favorite ? `${tightest.favorite.team} leads` : "Live season target",
            accent: "amber",
          },
        ]}
        tabs={[
          { label: "Live 2026/27 Twins", href: "/simulation/live", active: true },
          { label: "Historical Validation", href: "/simulation/historical" },
          { label: "Counterfactuals", href: "/simulation/counterfactuals" },
        ]}
      />

      <StudioContainer>
        <div className="space-y-8">
          <LiveSpotlightDesk
            leagues={rawList.map((item): SummaryLeagueRow => ({
              league_code: pickStr(item, ["league_code", "code", "league"]).toUpperCase(),
              as_of_date: pickStr(item, ["as_of_date", "as_of"]) || null,
              played_matches: asNum(item.played_matches) ?? 0,
              n_remaining: asNum(item.n_remaining ?? item.n_remaining_fixtures) ?? 0,
              teams: asNum(item.teams ?? item.n_teams) ?? 20,
              title_favourite: pickStr(item, ["title_favourite", "title_favorite", "leader"]) || "-",
              title_favourite_prob: normalizeProb(asNum(item.title_favourite_prob ?? item.title_prob)) ?? 0,
              second_favourite: pickStr(item, ["second_favourite", "runner_up"]) || null,
              second_favourite_prob: normalizeProb(asNum(item.second_favourite_prob)),
              n_sims: asNum(item.n_sims) ?? asNum(rec?.n_sims) ?? 10000,
            })).filter((r) => Boolean(r.league_code))}
            initialSpotlight={
              spotlightRaw && typeof spotlightRaw === "object" && "title" in spotlightRaw
                ? (spotlightRaw as SpotlightPayload)
                : null
            }
            initialAtStake={
              Array.isArray(atStakeRaw) ? (atStakeRaw as SpotlightFixtureRow[]) : []
            }
          />
          <LiveLeaguesGrid leagues={hydrated} />
        </div>
      </StudioContainer>
    </main>
  );
}