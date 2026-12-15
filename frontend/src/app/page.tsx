import Link from "next/link";
import { apiGet } from "@/lib/api";
import type {
  ArenaSummaryResponse,
  LeagueInfo,
  LeakageGuardResponse,
  LiveSummaryResponse,
  ManifestResponse,
  RatingsSummaryResponse,
  ResearchSummaryResponse,
  RulesResponse,
  TeamRatingRow,
} from "@/lib/types";
import {
  asNum,
  asRecord,
  fmtDate,
  fmtInt,
  fmtModelName,
  fmtNum,
  fmtPct,
  fmtPVal,
  fmtRating,
  fmtSigned,
  shortHash,
} from "@/lib/format";
import { OpenAuditButton } from "@/components/QuickTriggers";
import { ClubCrest, LeagueBadge } from "@/components/SportsBadges";
import { MatchupSandbox, QuantTelemetryTape } from "@/components/OverviewQuantDesk";

export const dynamic = "force-dynamic";

interface HomeClubRow {
  key: string;
  world_rank: number;
  team_name: string;
  last_league: string;
  elo: number;
  golo_net: number | null;
}

const PRIMARY_CTA =
  "inline-flex items-center justify-center gap-1.5 rounded-md bg-accent-emerald px-3.5 py-2 text-xs font-semibold text-on-accent-emerald transition-opacity hover:opacity-90";
const SECONDARY_CTA =
  "inline-flex items-center justify-center gap-1.5 rounded-md border border-border-strong bg-surface px-3.5 py-2 text-xs font-semibold text-text-primary transition-colors hover:border-accent-emerald hover:text-accent-emerald";

export default async function HomePage() {
  const [
    leaguesRes,
    ratingsRes,
    topClubsRes,
    arenaRes,
    researchRes,
    rulesRes,
    liveRes,
    manifestRes,
    leakageRes,
  ] = await Promise.allSettled([
    apiGet<LeagueInfo[]>("/leagues"),
    apiGet<RatingsSummaryResponse>("/ratings/summary"),
    apiGet<TeamRatingRow[]>("/ratings/top?limit=250"),
    apiGet<ArenaSummaryResponse>("/arena/summary"),
    apiGet<ResearchSummaryResponse>("/research/summary"),
    apiGet<RulesResponse>("/research/rules"),
    apiGet<LiveSummaryResponse>("/simulation/live"),
    apiGet<ManifestResponse>("/manifest"),
    apiGet<LeakageGuardResponse>("/features/leakage"),
  ]);

  const leaguesData = leaguesRes.status === "fulfilled" ? leaguesRes.value : [];
  const ratings = ratingsRes.status === "fulfilled" ? ratingsRes.value : null;
  const arena = arenaRes.status === "fulfilled" ? arenaRes.value : null;
  const research = researchRes.status === "fulfilled" ? researchRes.value : null;
  const rules = rulesRes.status === "fulfilled" ? rulesRes.value : null;
  const live = liveRes.status === "fulfilled" ? liveRes.value : null;
  const manifest = manifestRes.status === "fulfilled" ? manifestRes.value : null;
  const leakage = leakageRes.status === "fulfilled" ? leakageRes.value : null;

  const apiOnline = [leaguesRes, ratingsRes, arenaRes, researchRes, liveRes].some(
    (r) => r.status === "fulfilled"
  );

  const top10Clubs: HomeClubRow[] =
    topClubsRes.status === "fulfilled" && topClubsRes.value.length > 0
      ? topClubsRes.value.slice(0, 10).map((c) => ({
          key: c.team_id,
          world_rank: c.world_rank,
          team_name: c.team_name,
          last_league: c.last_league,
          elo: c.elo,
          golo_net: c.golo_net ?? null,
        }))
      : (ratings?.top25_global?.slice(0, 10) ?? []).map((c) => {
          const rec = asRecord(c);
          return {
            key: `${c.world_rank}-${c.team_name}`,
            world_rank: c.world_rank,
            team_name: c.team_name,
            last_league: c.last_league,
            elo: c.elo,
            golo_net: asNum(rec?.golo_net),
          };
        });

  const leagueByCode = new Map<string, LeagueInfo>();
  for (const lg of leaguesData) leagueByCode.set(lg.league_code, lg);

  const liveLeagues = [...(live?.leagues ?? [])].sort(
    (a, b) => a.title_favourite_prob - b.title_favourite_prob
  );
  const leaderboard = [...(arena?.leaderboard ?? [])].sort((a, b) => a.rps - b.rps);
  const climRps = leaderboard.find((m) => m.model === "climatology")?.rps ?? null;

  const fingerprints = asRecord(manifest?.fingerprints);

  const hfaBlock = asRecord(research?.home_advantage);
  const hfaMeta = asRecord(hfaBlock?.league_slope_meta);
  const covBlock = asRecord(research?.covid);
  const covGoals = asRecord(covBlock?.pooled_goals);
  const varFoulRow = rules?.var_did?.find((r) => r.outcome === "home_fouls_diff") ?? null;
  const refBlock = asRecord(research?.referee);
  const refVar = asRecord(refBlock?.variance_components);
  const refWls = asRecord(refBlock?.home_win_on_eb_card_bias_wls);
  const proBlock = asRecord(research?.promotion);
  const proPaired = asRecord(proBlock?.pre_to_first_paired);
  const proSurv = asRecord(proBlock?.survival);

  const studies = [
    {
      href: "/research/home-advantage",
      title: "Home Advantage Decay (31-Year Meta-Analysis)",
      estimate: `${fmtSigned(asNum(hfaMeta?.pooled), 4)} goals/decade`,
      ci: `95% CI [${fmtNum(asNum(hfaMeta?.ci_low), 3)}, ${fmtNum(asNum(hfaMeta?.ci_high), 3)}]`,
      stat: `I\u00B2 ${fmtNum(asNum(hfaMeta?.I2_percent), 1)}% · p=${fmtPVal(asNum(hfaMeta?.p_value))}`,
      note: `${fmtInt(asNum(hfaBlock?.n_leagues_negative_slope))} of ${fmtInt(leaguesData.length)} leagues declining`,
      negative: true,
    },
    {
      href: "/research/covid",
      title: "COVID-19 Behind-Closed-Doors Quasi-Experiment",
      estimate: `${fmtSigned(asNum(covGoals?.pooled), 3)} goals/match`,
      ci: `95% CI [${fmtNum(asNum(covGoals?.ci_low), 3)}, ${fmtNum(asNum(covGoals?.ci_high), 3)}]`,
      stat: `p=${fmtPVal(asNum(covGoals?.p_value))}`,
      note: `Negative in ${fmtInt(asNum(covBlock?.n_leagues_negative_goal_effect))}/${fmtInt(asNum(covBlock?.n_leagues))} leagues`,
      negative: true,
    },
    {
      href: "/research/rules",
      title: "VAR & Five-Substitutions Staggered DiD",
      estimate: `${fmtSigned(varFoulRow?.coef, 3)} home foul diff`,
      ci: `95% CI [${fmtNum(varFoulRow?.ci_low, 3)}, ${fmtNum(varFoulRow?.ci_high, 3)}]`,
      stat: `p=${fmtPVal(varFoulRow?.p_value)}`,
      note: `${fmtInt(rules?.summary?.var_sample_matches)} matched fixtures`,
      negative: (varFoulRow?.coef ?? 0) < 0,
    },
    {
      href: "/research/referee",
      title: "British Referee Card Bias (Empirical Bayes)",
      estimate: `${fmtPct(asNum(refVar?.icc), 2)} referee ICC`,
      ci: `${fmtInt(asNum(refBlock?.n_referees_analysed))} referees`,
      stat: `WLS home-win p=${fmtPVal(asNum(refWls?.p_value))}`,
      note: `${fmtInt(asNum(refBlock?.n_matches))} British fixtures`,
      negative: false,
    },
    {
      href: "/research/promotion",
      title: "Promotion Shock & 3-Season Survival",
      estimate: `${fmtSigned(asNum(proPaired?.mean_ppg_drop), 3)} PPG drop`,
      ci: `Paired t=${fmtNum(asNum(proPaired?.t_ppg_drop), 1)}`,
      stat: `${fmtPct(asNum(proSurv?.share_relegated_within_3_seasons))} relegated within 3 seasons`,
      note: `${fmtInt(asNum(proBlock?.n_promotion_events))} promotion events`,
      negative: true,
    },
  ];

  const liveSimsPerLeague = live?.n_sims;

  const sandboxClubs =
    topClubsRes.status === "fulfilled" && topClubsRes.value.length > 0
      ? topClubsRes.value.map((c) => ({
          team_id: c.team_id,
          team_name: c.team_name,
          last_league: c.last_league,
          elo: c.elo,
          golo_net: c.golo_net ?? null,
        }))
      : top10Clubs.map((c) => ({
          team_id: c.key,
          team_name: c.team_name,
          last_league: c.last_league,
          elo: c.elo,
          golo_net: c.golo_net,
        }));

  const telemetryStats = {
    topClub: top10Clubs[0]?.team_name ?? "Leader",
    topClubElo: top10Clubs[0]?.elo ?? 2000,
    bestModel: leaderboard[0] ? fmtModelName(leaderboard[0].model) : "Calibrated",
    bestModelRps: leaderboard[0]?.rps ?? 0.19,
    nMatches: ratings?.n_matches_enriched ?? 508788,
    nClubs: ratings?.n_clubs ?? 1290,
    nLeagues: leaguesData.length || 38,
    nSims: live?.n_sims ?? 10000,
    firewallOk: Boolean(leakage?.all_passed),
  };

  return (
    <main className="pb-16">
      <QuantTelemetryTape stats={telemetryStats} />
      <section className="border-b border-border-subtle bg-surface">
        <div className="mx-auto max-w-[1440px] px-4 pb-8 pt-8 md:px-6 md:pt-10">
          <div className="grid gap-8 lg:grid-cols-[1.35fr_0.65fr] lg:items-end">
            <div>
              <div className="mb-3 flex flex-wrap items-center gap-2 font-mono text-[10px] font-semibold uppercase tracking-[0.16em] text-accent-emerald">
                <span>Pure-Football Research Cockpit</span>
                <span className="text-text-muted" aria-hidden="true">/</span>
                <span className="text-text-muted">On-pitch signals only</span>
              </div>
              <h1 className="max-w-3xl font-display text-3xl font-bold leading-[1.08] tracking-tight text-text-primary md:text-[46px]">
                Football Econometrics &amp; Rating Desk
              </h1>
              <p className="mt-3 max-w-2xl text-sm leading-relaxed text-text-secondary md:text-[15px]">
                {fmtInt(leaguesData.length || 38)} leagues &middot;{" "}
                <span className="num">{fmtInt(ratings?.n_matches_enriched)}</span> clean matches &middot;{" "}
                <span className="num">{fmtInt(ratings?.n_clubs)}</span> clubs &middot;{" "}
                <span className="num">{fmtInt(arena?.n_oos_matches)}</span> walk-forward tests.
                Every rating, forecast, and causal estimate is recomputed from reconciled match data.
              </p>

              <div className="mt-5 flex flex-wrap items-center gap-2">
                <Link href="/simulation/live" className={PRIMARY_CTA}>
                  Open a League Twin &rarr;
                </Link>
                <Link href="/ratings" className={SECONDARY_CTA}>
                  Compare Clubs
                </Link>
                <Link href="/simulation/counterfactuals" className={SECONDARY_CTA}>
                  Run Counterfactuals
                </Link>
                <Link href="/research" className={SECONDARY_CTA}>
                  Inspect Causal Studies
                </Link>
              </div>
            </div>

            <div className="rounded-xl border border-border-subtle bg-canvas p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-mono text-[10px] font-semibold uppercase tracking-widest text-text-muted">
                  Data Integrity
                </span>
                <span
                  className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 font-mono text-[10px] font-bold uppercase ${
                    leakage?.all_passed
                      ? "bg-accent-emerald-soft text-accent-emerald"
                      : "bg-accent-gold-soft text-accent-gold"
                  }`}
                >
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      leakage?.all_passed ? "bg-accent-emerald" : "bg-accent-gold"
                    }`}
                    aria-hidden="true"
                  />
                  {leakage?.all_passed
                    ? "Leakage Firewall 5/5"
                    : apiOnline
                      ? "Firewall pending"
                      : "API offline"}
                </span>
              </div>
              <dl className="mt-3 space-y-2 font-mono text-[11px]">
                <div className="flex items-center justify-between gap-3">
                  <dt className="text-text-muted">Data SHA-256</dt>
                  <dd className="num font-semibold text-text-primary">
                    {shortHash(
                      typeof fingerprints?.data_fingerprint === "string"
                        ? fingerprints.data_fingerprint
                        : null,
                      12
                    )}
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-3">
                  <dt className="text-text-muted">Pre-match features</dt>
                  <dd className="num font-semibold text-text-primary">
                    {fmtInt(leakage?.n_features)}
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-3">
                  <dt className="text-text-muted">Simulation runs</dt>
                  <dd className="num font-semibold text-text-primary">
                    {liveSimsPerLeague != null ? fmtInt(liveSimsPerLeague) : "\u2014"}
                  </dd>
                </div>
              </dl>
              <div className="mt-4 flex flex-wrap items-center gap-3 border-t border-border-subtle pt-3 font-mono text-[11px]">
                <OpenAuditButton
                  label="Open Audit Drawer"
                  className="font-semibold text-accent-emerald underline-offset-4 hover:underline"
                />
                <Link
                  href="/observatory"
                  className="font-semibold text-text-secondary underline-offset-4 hover:text-text-primary hover:underline"
                >
                  Atlas Map &rarr;
                </Link>
              </div>
            </div>
          </div>

          {!apiOnline && (
            <div
              role="status"
              className="mt-6 rounded-lg border border-accent-gold/40 bg-accent-gold-soft px-4 py-3 text-xs text-text-primary"
            >
              The FastAPI backend is not reachable right now. Start it on{" "}
              <code className="font-mono">127.0.0.1:8000</code> to populate live tables and charts.
            </div>
          )}
        </div>
      </section>

      <div className="mx-auto max-w-[1440px] px-4 pt-7 md:px-6">
        <div className="grid gap-8 lg:grid-cols-[1.1fr_0.95fr_1fr]">
          <section className="min-w-0 border-t-2 border-border-strong pt-3">
            <div className="mb-3 flex items-baseline justify-between gap-3">
              <div>
                <h2 className="font-display text-base font-bold text-text-primary">
                  Live {live?.season_label ?? "2026/27"} Title Races
                </h2>
                <p className="text-xs text-text-muted">
                  {fmtInt(live?.n_sims)} Monte Carlo runs per league, sorted tightest first.
                </p>
              </div>
              <Link
                href="/simulation/live"
                className="shrink-0 font-mono text-[11px] font-semibold text-accent-emerald hover:underline"
              >
                All Twins &rarr;
              </Link>
            </div>

            <div className="studio-card custom-scrollbar overflow-x-auto">
              <table className="studio-table min-w-[420px]">
                <thead>
                  <tr>
                    <th className="sticky-col text-left">League</th>
                    <th className="text-left">Favourite / Chaser</th>
                    <th className="text-right">Title %</th>
                    <th className="text-right">Left</th>
                  </tr>
                </thead>
                <tbody>
                  {liveLeagues.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="py-6 text-center text-xs text-text-muted">
                        Live league twins unavailable.
                      </td>
                    </tr>
                  ) : (
                    liveLeagues.map((row) => {
                      const info = leagueByCode.get(row.league_code);
                      const pct = Math.max(0, Math.min(100, row.title_favourite_prob * 100));
                      return (
                        <tr key={row.league_code}>
                          <td className="sticky-col whitespace-nowrap">
                            <Link
                              href={`/simulation/live/${row.league_code}`}
                              className="inline-flex items-center transition-opacity hover:opacity-85"
                            >
                              <LeagueBadge code={row.league_code} compact />
                            </Link>
                            <div className="mt-0.5 text-[10.5px] text-text-muted">
                              {info?.country ?? row.league_code}
                            </div>
                          </td>
                          <td>
                            <Link
                              href={`/simulation/live/${row.league_code}`}
                              className="inline-flex items-center gap-2 font-semibold text-text-primary transition-colors hover:text-accent-emerald"
                            >
                              <ClubCrest name={row.title_favourite} size={20} />
                              <span>{row.title_favourite}</span>
                            </Link>
                            <div className="mt-1 flex h-1 w-28 overflow-hidden rounded-full bg-subtle">
                              <div
                                className="h-full rounded-full bg-accent-emerald"
                                style={{ width: `${pct}%` }}
                              />
                            </div>
                            {row.second_favourite && (
                              <div className="mt-0.5 text-[11px] text-text-muted">
                                2nd: {row.second_favourite} ({fmtPct(row.second_favourite_prob)})
                              </div>
                            )}
                          </td>
                          <td className="num text-right font-bold text-accent-emerald">
                            {fmtPct(row.title_favourite_prob)}
                          </td>
                          <td className="num text-right text-xs text-text-muted">
                            {fmtInt(row.n_remaining)}
                            <div className="text-[10px]">{fmtDate(row.as_of_date)}</div>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </section>

          <section className="min-w-0 border-t-2 border-border-strong pt-3">
            <div className="mb-3 flex items-baseline justify-between gap-3">
              <div>
                <h2 className="font-display text-base font-bold text-text-primary">
                  World Top 10 Clubs
                </h2>
                <p className="text-xs text-text-muted">
                  Sequential Elo &amp; Golo net strength across {fmtInt(ratings?.n_clubs)} clubs.
                </p>
              </div>
              <Link
                href="/ratings"
                className="shrink-0 font-mono text-[11px] font-semibold text-accent-emerald hover:underline"
              >
                Full Table &rarr;
              </Link>
            </div>

            <div className="studio-card custom-scrollbar overflow-x-auto">
              <table className="studio-table min-w-[360px]">
                <thead>
                  <tr>
                    <th className="w-10 text-left">#</th>
                    <th className="sticky-col text-left">Club</th>
                    <th className="text-right">Elo</th>
                    <th className="text-right">Golo Net</th>
                  </tr>
                </thead>
                <tbody>
                  {top10Clubs.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="py-6 text-center text-xs text-text-muted">
                        Club ratings unavailable.
                      </td>
                    </tr>
                  ) : (
                    top10Clubs.map((c) => (
                      <tr key={c.key}>
                        <td className="num text-xs text-text-muted">{c.world_rank}</td>
                        <td className="sticky-col">
                          <div className="inline-flex items-center gap-2">
                            <ClubCrest name={c.team_name} size={20} />
                            <span className="font-semibold text-text-primary">{c.team_name}</span>
                            <span className="font-mono text-[10px] text-text-muted">
                              {c.last_league}
                            </span>
                          </div>
                        </td>
                        <td className="num text-right font-bold text-text-primary">
                          {fmtRating(c.elo)}
                        </td>
                        <td className="num text-right text-xs text-accent-emerald">
                          {c.golo_net != null ? fmtSigned(c.golo_net, 2) : "-"}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>

          <section className="min-w-0 border-t-2 border-border-strong pt-3">
            <div className="mb-3 flex items-baseline justify-between gap-3">
              <div>
                <h2 className="font-display text-base font-bold text-text-primary">
                  Walk-Forward Model Arena
                </h2>
                <p className="text-xs text-text-muted">
                  {fmtInt(arena?.n_oos_matches)} OOS matches (2021 to 2025), ranked by RPS.
                </p>
              </div>
              <Link
                href="/arena"
                className="shrink-0 font-mono text-[11px] font-semibold text-accent-emerald hover:underline"
              >
                DM Matrix &rarr;
              </Link>
            </div>

            <div className="studio-card custom-scrollbar overflow-x-auto">
              <table className="studio-table min-w-[360px]">
                <thead>
                  <tr>
                    <th className="sticky-col text-left">Model</th>
                    <th className="text-right">RPS</th>
                    <th className="text-right">&Delta; Clim</th>
                    <th className="text-right">ECE</th>
                  </tr>
                </thead>
                <tbody>
                  {leaderboard.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="py-6 text-center text-xs text-text-muted">
                        Arena leaderboard unavailable.
                      </td>
                    </tr>
                  ) : (
                    leaderboard.map((m, idx) => {
                      const delta = climRps != null ? m.rps - climRps : null;
                      return (
                        <tr key={m.model}>
                          <td className="sticky-col font-semibold text-text-primary">
                            {fmtModelName(m.model)}
                            {idx === 0 && (
                              <span className="ml-1.5 rounded bg-accent-emerald-soft px-1 py-0.5 font-mono text-[9px] font-bold text-accent-emerald">
                                #1
                              </span>
                            )}
                          </td>
                          <td className="num text-right font-bold text-text-primary">
                            {fmtNum(m.rps, 4)}
                          </td>
                          <td
                            className={`num text-right text-xs ${
                              delta != null && delta < 0
                                ? "font-semibold text-accent-emerald"
                                : "text-text-muted"
                            }`}
                          >
                            {delta != null && m.model !== "climatology"
                              ? fmtSigned(delta, 4)
                              : "-"}
                          </td>
                          <td className="num text-right text-xs text-text-secondary">
                            {fmtNum(m.ece, 4)}
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>

            <div className="mt-4 space-y-1.5 border-t border-border-subtle pt-3 font-mono text-[11px] text-text-secondary">
              <div className="flex justify-between gap-3">
                <span>Diebold-Mariano sig. pairs (FDR &lt; 0.05)</span>
                <strong className="num text-text-primary">
                  {fmtInt(arena?.dm_significant_pairs_calibrated_fdr_05)}/{fmtInt(arena?.dm_n_pairs)}
                </strong>
              </div>
              <div className="flex justify-between gap-3">
                <span>Dixon-Coles max matrix sum error</span>
                <strong className="num text-accent-emerald">
                  {ratings?.dc_checks?.max_abs_matrix_sum_error != null
                    ? ratings.dc_checks.max_abs_matrix_sum_error.toExponential(2)
                    : "-"}
                </strong>
              </div>
              <div className="flex justify-between gap-3">
                <span>Causal pre-match features</span>
                <strong className="num text-text-primary">{fmtInt(leakage?.n_features)}</strong>
              </div>
            </div>
          </section>
        </div>

        <MatchupSandbox clubs={sandboxClubs} />

        <section className="mt-12 border-t-2 border-border-strong pt-3">
          <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
            <div>
              <h2 className="font-display text-lg font-bold text-text-primary">Empirical Studies</h2>
              <p className="text-xs text-text-muted">
                Quasi-experimental and longitudinal estimates computed directly from the 38-league Parquet archive.
              </p>
            </div>
            <div className="flex items-center gap-4 font-mono text-[11px]">
              <Link href="/research" className="font-semibold text-accent-emerald hover:underline">
                All Studies &rarr;
              </Link>
              <Link href="/report" className="font-semibold text-text-primary hover:underline">
                Master Report &rarr;
              </Link>
            </div>
          </div>

          <div className="studio-card custom-scrollbar overflow-x-auto">
            <table className="studio-table min-w-[760px]">
              <thead>
                <tr>
                  <th className="sticky-col text-left">Study</th>
                  <th className="text-right">Headline Estimate</th>
                  <th className="text-left">Uncertainty / Test</th>
                  <th className="text-left">Sample Scope</th>
                </tr>
              </thead>
              <tbody>
                {studies.map((s) => (
                  <tr key={s.href}>
                    <td className="sticky-col">
                      <Link
                        href={s.href}
                        className="font-semibold text-text-primary transition-colors hover:text-accent-emerald hover:underline"
                      >
                        {s.title}
                      </Link>
                    </td>
                    <td
                      className={`num text-right font-bold ${
                        s.negative ? "text-accent-rose" : "text-text-primary"
                      }`}
                    >
                      {s.estimate}
                    </td>
                    <td className="num text-xs text-text-secondary">
                      {s.ci} &middot; {s.stat}
                    </td>
                    <td className="text-xs text-text-muted">{s.note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </main>
  );
}
