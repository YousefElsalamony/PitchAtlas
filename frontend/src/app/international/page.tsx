"use client";
/* eslint-disable @next/next/no-img-element */

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { CLUB_BADGE_MAP, NATION_BADGE_MAP } from "@/lib/badgeManifest";
import { PlayerPortrait } from "@/components/PlayerPortrait";

interface NationRank {
  rank: number;
  team: string;
  elo: number;
  matches: number;
  wins: number;
  draws: number;
  losses: number;
  win_rate: number;
}

interface IntlAtlas {
  n_matches: number;
  n_nations: number;
  date_min: string;
  date_max: string;
  rankings: NationRank[];
}

interface UclClubTitle {
  club: string;
  titles: number;
  runners_up: number;
  last_title: string;
}

interface UclFinal {
  season: string;
  winner: string;
  score: string;
  runner_up: string;
  venue: string;
}

interface UclStanding {
  rank: number;
  team: string;
  played: number;
  w: number;
  d: number;
  l: number;
  gf: number;
  ga: number;
  gd: number;
  pts: number;
}

interface RecentMatch {
  date: string;
  home: string;
  away: string;
  hg: number;
  ag: number;
}

interface WcNation {
  nation: string;
  titles: number;
  runners_up: number;
  years: number[];
}

interface WcEdition {
  year: number;
  host: string;
  winner: string;
  score: string;
  runner_up: string;
  third_place: string;
}

interface ContCup {
  name: string;
  confederation: string;
  top_clubs: { club: string; titles: number; runners_up: number }[];
}

interface ScorerBlock {
  league_code: string;
  league: string;
  source: string;
  leaders: { player: string; club: string; goals: string; league_code: string; league: string }[];
}

interface FifaRankRow {
  fifa_rank: number;
  nation: string;
  fifa_points: number;
}

interface WorldEncyclopedia {
  generated_at: string;
  sources: string[];
  ucl: {
    n_finals: number;
    live_season: string;
    live_source: string;
    all_time_clubs: UclClubTitle[];
    finals: UclFinal[];
    live_standings: UclStanding[];
    recent_matches: RecentMatch[];
  };
  world_cup: {
    n_editions: number;
    latest_year: number;
    all_time_nations: WcNation[];
    tournaments: WcEdition[];
  };
  continental_cups: ContCup[];
  top_scorers_2026_27?: Record<string, ScorerBlock>;
  fifa_world_ranking?: FifaRankRow[];
}

type TabId = "worldcup" | "ucl" | "cups" | "scorers" | "nations";

function normalizeKey(name: string): string {
  return name
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/&/g, " and ")
    .replace(/[^a-z0-9\s]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function MiniCrest({ name }: { name: string }) {
  const src = CLUB_BADGE_MAP[normalizeKey(name)];
  if (!src) {
    return (
      <span className="inline-flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full border border-border-subtle bg-canvas font-mono text-[9px] font-bold text-text-muted">
        {name.slice(0, 2).toUpperCase()}
      </span>
    );
  }
  return (
    /* eslint-disable-next-line @next/next/no-img-element */
    <img
      src={src}
      alt={name}
      width={18}
      height={18}
      loading="lazy"
      className="h-[18px] w-[18px] shrink-0 object-contain"
    />
  );
}

export default function InternationalAtlasPage() {
  const [tab, setTab] = useState<TabId>("worldcup");
  const [portraitMap, setPortraitMap] = useState<Record<string, string>>({});
  useEffect(() => {
    fetch("/data/golden_boot_portraits.json")
      .then((r) => (r.ok ? r.json() : {}))
      .then((d: Record<string, string>) => {
        if (d && typeof d === "object") setPortraitMap(d);
      })
      .catch(() => {});
  }, []);
  const [atlas, setAtlas] = useState<IntlAtlas | null>(null);
  const [encyclo, setEncyclo] = useState<WorldEncyclopedia | null>(null);
  const [query, setQuery] = useState("");
  const [showAllFinals, setShowAllFinals] = useState(false);

  useEffect(() => {
    let cancelled = false;
    fetch("/data/international_atlas.json")
      .then((r) => (r.ok ? r.json() : null))
      .then((d: IntlAtlas | null) => {
        if (!cancelled && d) setAtlas(d);
      })
      .catch(() => {});
    fetch("/data/world_football_encyclopedia.json")
      .then((r) => (r.ok ? r.json() : null))
      .then((d: WorldEncyclopedia | null) => {
        if (!cancelled && d) setEncyclo(d);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);


const lookupClubCrest = (name?: string | null): string | null => {
  if (!name) return null;
  const k = normalizeKey(name);
  return (
    CLUB_BADGE_MAP[k] ??
    CLUB_BADGE_MAP[k.replace(/\b(fc|cf|ac|sc|afc|club)\b/g, "").replace(/\s+/g, " ").trim()] ??
    null
  );
};

  const eloByNation = useMemo(() => {
    const m = new Map<string, NationRank>();
    for (const r of atlas?.rankings ?? []) {
      m.set(normalizeKey(r.team), r);
    }
    return m;
  }, [atlas]);

  const filteredNations = useMemo(() => {
    const rows = atlas?.rankings ?? [];
    const q = query.trim().toLowerCase();
    if (!q) return rows.slice(0, 100);
    return rows.filter((r) => r.team.toLowerCase().includes(q)).slice(0, 100);
  }, [atlas, query]);

  const scorerBlocks = useMemo(
    () => Object.values(encyclo?.top_scorers_2026_27 ?? {}),
    [encyclo],
  );

  return (
    <main className="mx-auto max-w-7xl space-y-6 px-4 py-8 sm:px-6">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-border-subtle pb-5">
        <div className="space-y-2">
          <div className="font-mono text-[11px] font-semibold uppercase tracking-[0.14em] text-accent">
            Global Tournaments &amp; International Observatory
          </div>
          <h1 className="text-3xl font-bold tracking-tight text-text-primary sm:text-4xl">
            FIFA World Cup, UEFA Champions League &amp; Nations Elo
          </h1>
          <p className="max-w-3xl text-sm text-text-secondary">
            Complete international and continental football encyclopedia combining{" "}
            <span className="font-semibold text-text-primary">
              {(atlas?.n_matches ?? 50093).toLocaleString("en-US")} international matches
            </span>{" "}
            (1872&ndash;2026), every{" "}
            <span className="font-semibold text-text-primary">FIFA World Cup (1930&ndash;2026)</span>,
            all{" "}
            <span className="font-semibold text-text-primary">
              {encyclo?.ucl.n_finals ?? 71} UEFA Champions League finals (1955&ndash;2026)
            </span>{" "}
            plus live 2026/27 standings, Golden Boot leaders, and CAF / AFC / CONMEBOL honours.
          </p>
        </div>
        <Link
          href="/lab"
          className="rounded-lg border border-text-primary bg-text-primary px-4 py-2 font-mono text-xs font-semibold text-text-inverse transition-opacity hover:opacity-90"
        >
          Open Analytics Lab &rarr;
        </Link>
      </div>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-xl border border-border-subtle bg-surface p-4">
          <div className="font-mono text-[10px] uppercase tracking-wider text-text-muted">FIFA World Cup</div>
          <div className="num mt-1 text-2xl font-bold text-text-primary">
            {encyclo?.world_cup.n_editions ?? 23} Editions
          </div>
          <div className="text-xs text-text-secondary">1930 &ndash; {encyclo?.world_cup.latest_year ?? 2026}</div>
        </div>
        <div className="rounded-xl border border-border-subtle bg-surface p-4">
          <div className="font-mono text-[10px] uppercase tracking-wider text-text-muted">UEFA Champions League</div>
          <div className="num mt-1 text-2xl font-bold text-text-primary">
            {encyclo?.ucl.n_finals ?? 71} Finals
          </div>
          <div className="text-xs text-text-secondary">
            1955/56 &ndash; Live 2026/27 ({encyclo?.ucl.live_standings?.length ?? 36} clubs)
          </div>
        </div>
        <div className="rounded-xl border border-border-subtle bg-surface p-4">
          <div className="font-mono text-[10px] uppercase tracking-wider text-text-muted">International Corpus</div>
          <div className="num mt-1 text-2xl font-bold text-text-primary">
            {(atlas?.n_matches ?? 50093).toLocaleString("en-US")}
          </div>
          <div className="text-xs text-text-secondary">
            {atlas?.n_nations ?? 245} national teams (1872&ndash;2026)
          </div>
        </div>
        <div className="rounded-xl border border-border-subtle bg-surface p-4">
          <div className="font-mono text-[10px] uppercase tracking-wider text-text-muted">Live 2026/27 Scorers</div>
          <div className="num mt-1 text-2xl font-bold text-text-primary">
            {scorerBlocks.length} Leagues
          </div>
          <div className="text-xs text-text-secondary">Top-5 Europe &middot; UCL &middot; EGY &middot; SAU</div>
        </div>
      </div>

      <div className="flex flex-wrap gap-2 border-b border-border-subtle pb-3">
        {(
          [
            { id: "worldcup", label: "FIFA World Cup (1930-2026)" },
            { id: "ucl", label: "UEFA Champions League (1955-2026)" },
            { id: "cups", label: "CAF · AFC · Libertadores" },
            { id: "scorers", label: "Golden Boot 2026/27" },
            { id: "nations", label: "FIFA vs PitchAtlas Elo" },
          ] as const
        ).map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setTab(t.id)}
            className={`rounded-lg border px-3.5 py-2 font-mono text-xs font-semibold transition-colors ${
              tab === t.id
                ? "border-text-primary bg-text-primary text-text-inverse"
                : "border-border-subtle bg-surface text-text-secondary hover:border-border-strong hover:text-text-primary"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === "worldcup" && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <div className="space-y-4 lg:col-span-4">
            <div className="rounded-xl border border-border-subtle bg-surface p-4">
              <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-text-primary">
                All-Time World Cup Champions
              </h2>
              <div className="mt-3 divide-y divide-border-subtle">
                {(encyclo?.world_cup.all_time_nations ?? []).map((n, i) => (
                  <div key={n.nation} className="flex items-center justify-between py-2 text-sm">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="w-4 shrink-0 font-mono text-xs text-text-muted">{i + 1}.</span>
                        {NATION_BADGE_MAP[normalizeKey(n.nation)] && (
                          <img
                            src={NATION_BADGE_MAP[normalizeKey(n.nation)]}
                            alt={n.nation}
                            loading="lazy"
                            className="h-4 w-5 shrink-0 object-contain"
                          />
                        )}
                        <span className="font-semibold text-text-primary">{n.nation}</span>
                      </div>
                      <div className="ml-5 font-mono text-[10px] text-text-muted">
                        {n.years.join(", ")}
                      </div>
                    </div>
                    <span className="num rounded bg-accent/15 px-2 py-0.5 font-mono text-xs font-bold text-accent">
                      {n.titles} {n.titles === 1 ? "Title" : "Titles"}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          </div>

          <div className="lg:col-span-8">
            <div className="overflow-hidden rounded-xl border border-border-subtle bg-surface">
              <div className="flex items-center justify-between border-b border-border-subtle px-4 py-3">
                <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-text-primary">
                  Every FIFA World Cup Final (1930&ndash;{encyclo?.world_cup.latest_year ?? 2026})
                </h2>
                <span className="font-mono text-[10px] text-text-muted">Source: FIFA / Wikipedia Archive</span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-border-subtle bg-canvas font-mono text-[10px] uppercase text-text-muted">
                      <th className="px-4 py-2.5">Year</th>
                      <th className="px-3 py-2.5">Host</th>
                      <th className="px-3 py-2.5">Champion</th>
                      <th className="px-3 py-2.5">Final Score</th>
                      <th className="px-3 py-2.5">Runner-Up</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border-subtle">
                    {(encyclo?.world_cup.tournaments ?? []).map((w) => (
                      <tr key={w.year} className="hover:bg-canvas/60">
                        <td className="num px-4 py-2 font-mono font-bold text-text-primary">{w.year}</td>
                        <td className="px-3 py-2 text-text-secondary">{w.host || "—"}</td>
                        <td className="px-3 py-2 font-semibold text-text-primary">
                          <span className="inline-flex items-center gap-1.5">
                            {NATION_BADGE_MAP[normalizeKey(w.winner)] && (
                              <img src={NATION_BADGE_MAP[normalizeKey(w.winner)]} alt={w.winner} loading="lazy" className="h-4 w-5 shrink-0 object-contain" />
                            )}
                            <span>{w.winner}</span>
                          </span>
                        </td>
                        <td className="num px-3 py-2 font-mono text-text-secondary">{w.score || "—"}</td>
                        <td className="px-3 py-2 text-text-secondary">
                          {w.runner_up ? (
                            <span className="inline-flex items-center gap-1.5">
                              {NATION_BADGE_MAP[normalizeKey(w.runner_up)] && (
                                <img src={NATION_BADGE_MAP[normalizeKey(w.runner_up)]} alt={w.runner_up} loading="lazy" className="h-4 w-5 shrink-0 object-contain" />
                              )}
                              <span>{w.runner_up}</span>
                            </span>
                          ) : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </div>
      )}

      {tab === "ucl" && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            <div className="lg:col-span-7">
              <div className="overflow-hidden rounded-xl border border-border-subtle bg-surface">
                <div className="flex items-center justify-between border-b border-border-subtle px-4 py-3">
                  <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-text-primary">
                    2026/27 UEFA Champions League Standings
                  </h2>
                  <span className="font-mono text-[10px] text-accent">
                    {encyclo?.ucl.live_source || "Live 2026/27"}
                  </span>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-border-subtle bg-canvas font-mono text-[10px] uppercase text-text-muted">
                        <th className="px-3 py-2">#</th>
                        <th className="px-3 py-2">Club</th>
                        <th className="px-2 py-2 text-right">P</th>
                        <th className="px-2 py-2 text-right">W</th>
                        <th className="px-2 py-2 text-right">D</th>
                        <th className="px-2 py-2 text-right">L</th>
                        <th className="px-2 py-2 text-right">GD</th>
                        <th className="px-3 py-2 text-right">Pts</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border-subtle">
                      {(encyclo?.ucl.live_standings ?? []).map((row) => (
                        <tr key={row.team} className="hover:bg-canvas/60">
                          <td className="num px-3 py-2 font-mono text-text-muted">{row.rank}</td>
                          <td className="px-3 py-2 font-medium text-text-primary">
                            <span className="inline-flex items-center gap-2">
                              <MiniCrest name={row.team} />
                              <span>{row.team}</span>
                            </span>
                          </td>
                          <td className="num px-2 py-2 text-right text-text-muted">{row.played}</td>
                          <td className="num px-2 py-2 text-right text-text-secondary">{row.w}</td>
                          <td className="num px-2 py-2 text-right text-text-secondary">{row.d}</td>
                          <td className="num px-2 py-2 text-right text-text-secondary">{row.l}</td>
                          <td className="num px-2 py-2 text-right text-text-secondary">
                            {row.gd > 0 ? `+${row.gd}` : row.gd}
                          </td>
                          <td className="num px-3 py-2 text-right font-mono font-bold text-text-primary">
                            {row.pts}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>

            <div className="space-y-5 lg:col-span-5">
              <div className="rounded-xl border border-border-subtle bg-surface p-4">
                <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-text-primary">
                  All-Time European Cup &amp; UCL Winners (1955&ndash;2026)
                </h2>
                <div className="mt-3 divide-y divide-border-subtle">
                  {(encyclo?.ucl.all_time_clubs ?? []).slice(0, 14).map((c, idx) => (
                    <div key={c.club} className="flex items-center justify-between py-2 text-xs">
                      <span className="inline-flex items-center gap-2 font-medium text-text-primary">
                        <span className="w-4 font-mono text-text-muted">{idx + 1}.</span>
                        <MiniCrest name={c.club} />
                        <span>{c.club}</span>
                      </span>
                      <span className="num font-mono font-bold text-text-primary">
                        {c.titles} <span className="font-normal text-text-muted">({c.runners_up} RU)</span>
                      </span>
                    </div>
                  ))}
                </div>
              </div>

              {(encyclo?.ucl.recent_matches?.length ?? 0) > 0 && (
                <div className="rounded-xl border border-border-subtle bg-surface p-4">
                  <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-text-primary">
                    Latest 2026/27 UCL Results
                  </h2>
                  <div className="mt-3 space-y-1.5">
                    {(encyclo?.ucl.recent_matches ?? []).slice(0, 10).map((m, i) => (
                      <div
                        key={`${m.date}-${m.home}-${i}`}
                        className="flex items-center justify-between rounded border border-border-subtle bg-canvas px-2.5 py-1.5 text-xs"
                      >
                        <span className="truncate font-medium text-text-primary">
                          {m.home} vs {m.away}
                        </span>
                        <span className="num ml-2 shrink-0 font-mono font-bold text-text-primary">
                          {m.hg}&ndash;{m.ag}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>

          <div className="overflow-hidden rounded-xl border border-border-subtle bg-surface">
            <div className="flex items-center justify-between border-b border-border-subtle px-4 py-3">
              <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-text-primary">
                UEFA Champions League Finals History ({encyclo?.ucl.n_finals ?? 0} Seasons)
              </h2>
              <button
                type="button"
                onClick={() => setShowAllFinals((v) => !v)}
                className="rounded border border-border-subtle bg-canvas px-2.5 py-1 font-mono text-[10px] font-semibold text-text-secondary hover:text-text-primary"
              >
                {showAllFinals ? "Show Recent 15" : "Show All 71 Finals (1956-2026)"}
              </button>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-border-subtle bg-canvas font-mono text-[10px] uppercase text-text-muted">
                    <th className="px-4 py-2">Season</th>
                    <th className="px-3 py-2">Winner</th>
                    <th className="px-3 py-2">Score</th>
                    <th className="px-3 py-2">Runner-Up</th>
                    <th className="px-3 py-2">Venue</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border-subtle">
                  {((showAllFinals ? encyclo?.ucl.finals : encyclo?.ucl.finals?.slice(0, 15)) ?? []).map((f, i) => (
                    <tr key={`${f.season}-${i}`} className="hover:bg-canvas/60">
                      <td className="num px-4 py-2 font-mono font-semibold text-text-primary">{f.season}</td>
                      <td className="px-3 py-2 font-semibold text-text-primary"><span className="inline-flex items-center gap-1.5">{lookupClubCrest(f.winner) && (<img src={lookupClubCrest(f.winner)!} alt={f.winner} loading="lazy" className="h-4 w-4 shrink-0 object-contain" />)}<span>{f.winner}</span></span></td>
                      <td className="num px-3 py-2 font-mono text-text-secondary">{f.score || "—"}</td>
                      <td className="px-3 py-2 text-text-secondary"><span className="inline-flex items-center gap-1.5">{lookupClubCrest(f.runner_up) && (<img src={lookupClubCrest(f.runner_up)!} alt={f.runner_up} loading="lazy" className="h-4 w-4 shrink-0 object-contain" />)}<span>{f.runner_up}</span></span></td>
                      <td className="px-3 py-2 text-text-muted">{f.venue || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {tab === "cups" && (
        <div className="grid grid-cols-1 gap-5 md:grid-cols-3">
          {(encyclo?.continental_cups ?? []).map((cup) => (
            <div key={cup.name} className="rounded-xl border border-border-subtle bg-surface p-5">
              <div className="font-mono text-[10px] uppercase tracking-wider text-accent">
                {cup.confederation}
              </div>
              <h2 className="mt-1 text-lg font-bold text-text-primary">{cup.name}</h2>
              <div className="mt-4 divide-y divide-border-subtle">
                {cup.top_clubs.map((cl, idx) => (
                  <div key={cl.club} className="flex items-center justify-between py-2 text-xs">
                    <span className="inline-flex items-center gap-2 font-medium text-text-primary">
                      <span className="w-4 font-mono text-text-muted">{idx + 1}.</span>
                      <MiniCrest name={cl.club} />
                      <span>{cl.club}</span>
                    </span>
                    <span className="num font-mono font-bold text-text-primary">
                      {cl.titles} {cl.titles === 1 ? "Title" : "Titles"}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}

      {tab === "scorers" && (
        <div className="grid grid-cols-1 gap-5 md:grid-cols-2 lg:grid-cols-3">
          {scorerBlocks.map((blk) => (
            <div key={blk.league_code} className="rounded-xl border border-border-subtle bg-surface p-4">
              <div className="flex items-center justify-between border-b border-border-subtle pb-2">
                <h2 className="text-sm font-bold text-text-primary">{blk.league}</h2>
                <span className="font-mono text-[10px] text-accent">{blk.league_code}</span>
              </div>
              <div className="mt-2 divide-y divide-border-subtle">
                {blk.leaders.slice(0, 8).map((p, idx) => {
                  const pSrc = portraitMap[p.player] ?? portraitMap[normalizeKey(p.player)] ?? null;
                  const cBadge = CLUB_BADGE_MAP[normalizeKey(p.club)] ?? null;
                  return (
                    <div key={`${blk.league_code}-${p.player}-${idx}`} className="flex items-center justify-between gap-2.5 py-2 text-xs">
                      <div className="flex min-w-0 items-center gap-2.5">
                        <span className="w-4 shrink-0 font-mono text-[11px] text-text-muted">{idx + 1}.</span>
                        <PlayerPortrait name={p.player} src={pSrc} size={34} highlight={idx === 0} />
                        <div className="min-w-0">
                          <div className="truncate font-semibold text-text-primary">{p.player}</div>
                          <div className="flex items-center gap-1.5 truncate text-[11px] text-text-muted">
                            {cBadge && (
                              <img
                                src={cBadge}
                                alt={p.club}
                                loading="lazy"
                                className="h-3.5 w-3.5 shrink-0 object-contain"
                              />
                            )}
                            <span className="truncate">{p.club}</span>
                          </div>
                        </div>
                      </div>
                      <span className="num shrink-0 rounded bg-canvas px-2 py-0.5 font-mono text-xs font-bold text-text-primary">
                        {p.goals}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      )}

      {tab === "nations" && (
        <div className="space-y-6">
          {(encyclo?.fifa_world_ranking?.length ?? 0) > 0 && (
            <div className="overflow-hidden rounded-xl border border-border-subtle bg-surface">
              <div className="flex items-center justify-between border-b border-border-subtle px-4 py-3">
                <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-text-primary">
                  Official FIFA Ranking vs PitchAtlas International Elo (Divergence Audit)
                </h2>
                <span className="font-mono text-[10px] text-text-muted">Top 30 FIFA Nations</span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-border-subtle bg-canvas font-mono text-[10px] uppercase text-text-muted">
                      <th className="px-4 py-2">FIFA #</th>
                      <th className="px-3 py-2">Nation</th>
                      <th className="px-3 py-2 text-right">FIFA Pts</th>
                      <th className="px-3 py-2 text-right">PitchAtlas Elo</th>
                      <th className="px-3 py-2 text-right">Elo #</th>
                      <th className="px-4 py-2 text-right">Rank Delta</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border-subtle">
                    {(encyclo?.fifa_world_ranking ?? []).slice(0, 30).map((f) => {
                      const elo = eloByNation.get(normalizeKey(f.nation));
                      const delta = elo ? f.fifa_rank - elo.rank : null;
                      return (
                        <tr key={f.nation} className="hover:bg-canvas/60">
                          <td className="num px-4 py-2 font-mono font-bold text-text-primary">{f.fifa_rank}</td>
                          <td className="px-3 py-2 font-semibold text-text-primary"><span className="inline-flex items-center gap-2">{NATION_BADGE_MAP[normalizeKey(f.nation)] && (<img src={NATION_BADGE_MAP[normalizeKey(f.nation)]} alt={f.nation} loading="lazy" className="h-4 w-5 shrink-0 object-contain" />)}<span>{f.nation}</span></span></td>
                          <td className="num px-3 py-2 text-right font-mono text-text-secondary">
                            {f.fifa_points.toFixed(1)}
                          </td>
                          <td className="num px-3 py-2 text-right font-mono font-bold text-text-primary">
                            {elo ? elo.elo.toFixed(1) : "—"}
                          </td>
                          <td className="num px-3 py-2 text-right font-mono text-text-secondary">
                            {elo ? `#${elo.rank}` : "—"}
                          </td>
                          <td
                            className={`num px-4 py-2 text-right font-mono font-semibold ${
                              delta !== null && delta > 0
                                ? "text-emerald-600"
                                : delta !== null && delta < 0
                                  ? "text-rose-600"
                                  : "text-text-muted"
                            }`}
                          >
                            {delta === null ? "—" : delta > 0 ? `+${delta} Elo` : `${delta}`}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search national team (Egypt, Argentina, Spain, Saudi Arabia, Morocco)..."
                className="w-full max-w-md rounded-lg border border-border-strong bg-surface px-3 py-2 text-xs text-text-primary placeholder:text-text-muted focus:border-accent focus:outline-none"
              />
              <div className="font-mono text-xs text-text-muted">
                Showing {filteredNations.length} of {atlas?.n_nations ?? 245} nations ({atlas?.date_min?.slice(0, 4) ?? "1872"}&ndash;{atlas?.date_max?.slice(0, 4) ?? "2026"})
              </div>
            </div>
            <div className="overflow-hidden rounded-xl border border-border-subtle bg-surface">
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-border-subtle bg-canvas font-mono text-[10px] uppercase text-text-muted">
                      <th className="px-4 py-2.5">#</th>
                      <th className="px-3 py-2.5">National Team</th>
                      <th className="px-3 py-2.5 text-right">Elo Rating</th>
                      <th className="px-3 py-2.5 text-right">Matches</th>
                      <th className="px-3 py-2.5 text-right">W / D / L</th>
                      <th className="px-4 py-2.5 text-right">Win %</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border-subtle">
                    {filteredNations.map((n) => (
                      <tr key={n.team} className="hover:bg-canvas/60">
                        <td className="num px-4 py-2 font-mono text-text-muted">{n.rank}</td>
                        <td className="px-3 py-2 font-semibold text-text-primary"><span className="inline-flex items-center gap-2">{NATION_BADGE_MAP[normalizeKey(n.team)] && (<img src={NATION_BADGE_MAP[normalizeKey(n.team)]} alt={n.team} loading="lazy" className="h-4 w-5 shrink-0 object-contain" />)}<span>{n.team}</span></span></td>
                        <td className="num px-3 py-2 text-right font-mono font-bold text-text-primary">
                          {n.elo.toFixed(1)}
                        </td>
                        <td className="num px-3 py-2 text-right font-mono text-text-secondary">
                          {n.matches.toLocaleString("en-US")}
                        </td>
                        <td className="num px-3 py-2 text-right font-mono text-text-muted">
                          {n.wins} / {n.draws} / {n.losses}
                        </td>
                        <td className="num px-4 py-2 text-right font-mono text-text-secondary">
                          {((typeof n.win_rate === "number" && Number.isFinite(n.win_rate) ? n.win_rate : n.matches > 0 ? n.wins / n.matches : 0) * 100).toFixed(1)}%
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </div>
      )}
    </main>
  );
}
