"use client";
/* eslint-disable @next/next/no-img-element */

import { useEffect, useState } from "react";
import Link from "next/link";
import { PlayerPortrait } from "@/components/PlayerPortrait";
import { CLUB_BADGE_MAP } from "@/lib/badgeManifest";
import { SeasonLeaderboardCard } from "@/components/SeasonLeaderboardCard";
import { API_BASE_URL as API_BASE } from "@/lib/config";

interface Competition {
  comp_id: string;
  name: string;
  category: string;
  country: string;
  founded_year: number;
}

interface EditionRow {
  edition_id: string;
  season_label: string;
  year_start: number;
  champion_name: string;
}

interface StandingRow {
  pos: number;
  club_name: string;
  played: number;
  won: number;
  drawn: number;
  lost: number;
  gf: number;
  ga: number;
  gd: number;
  points: number;
}

interface AwardRow {
  award_id: string;
  award_name: string;
  year: number;
  season_label: string;
  rank: number;
  player_id: string;
  player_name: string;
  club_name: string;
  points?: number | null;
  portrait_url?: string | null;
  portrait_tier?: string;
  era?: string;
}

const AWARDS_LIST = [
  { id: "BALLON_DOR", label: "Ballon d'Or (1956–2026)" },
  { id: "EUROPEAN_GOLDEN_SHOE", label: "European Golden Shoe (1968–2026)" },
  { id: "FIFA_THE_BEST", label: "FIFA World / The Best (1991–2025)" },
  { id: "UEFA_MEN_POTY", label: "UEFA Men's POTY (2011–2023)" },
  { id: "PUSKAS", label: "FIFA Puskás Award (2009–2025)" },
  { id: "CAF_POTY", label: "African Player of the Year (1970–2026)" },
  { id: "AFC_POTY", label: "Asian Player of the Year (1988–2026)" },
  { id: "KOPA", label: "Kopa Trophy (2018–2026)" },
  { id: "YASHIN", label: "Yashin Trophy (2019–2026)" },
  { id: "BALLON_DOR_FEMININ", label: "Ballon d'Or Féminin (2018–2026)" },
  { id: "FIFA_BEST_WOMEN", label: "The Best FIFA Women (2016–2025)" },
  { id: "FIFA_WOMEN_POTY", label: "FIFA Women's World Player (2001–2015)" },
  { id: "UEFA_WOMEN_POTY", label: "UEFA Women's POTY (2013–2023)" },
];


function normalizeClubBadgeKey(name: string): string {
  return name
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/&/g, " and ")
    .replace(/[^a-z0-9\s]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}
function lookupClubBadge(name?: string | null): string | null {
  if (!name) return null;
  const k = normalizeClubBadgeKey(name);
  return (
    CLUB_BADGE_MAP[k] ??
    CLUB_BADGE_MAP[k.replace(/\b(fc|sc|cf|ac|afc|club)\b/g, "").replace(/\s+/g, " ").trim()] ??
    null
  );
}

function ZoneBar({ pos, total }: { pos: number; total: number }) {
  let color = "bg-transparent";
  if (pos === 1) color = "bg-emerald-400";
  else if (pos <= 4) color = "bg-sky-500";
  else if (pos === 5) color = "bg-amber-500";
  else if (total >= 16 && pos > total - 3) color = "bg-rose-500";
  return <span className={`inline-block h-6 w-1 rounded-full ${color}`} />;
}

export default function HistoricalArchivePage() {
  const [tab, setTab] = useState<"overview" | "scorers" | "standings" | "champions" | "awards">("overview");
  const [comps, setComps] = useState<Competition[]>([]);
  const [compId, setCompId] = useState("E0");
  const [summary, setSummary] = useState<Record<string, number>>({});

  const [editions, setEditions] = useState<EditionRow[]>([]);
  const [standings, setStandings] = useState<{ season_label: string; available_seasons: string[]; rows: StandingRow[] } | null>(null);
  const [standingsSeason, setStandingsSeason] = useState("");
  const [awardId, setAwardId] = useState("BALLON_DOR");
  const [awards, setAwards] = useState<AwardRow[]>([]);

  useEffect(() => {
    fetch(`${API_BASE}/history/competitions`).then((r) => r.json()).then(setComps).catch(() => {});
    fetch(`${API_BASE}/history/summary`).then((r) => r.json()).then(setSummary).catch(() => {});
  }, []);

  useEffect(() => {
    if (tab === "champions") {
      fetch(`${API_BASE}/history/editions/${compId}`)
        .then((r) => r.json())
        .then(setEditions)
        .catch(() => setEditions([]));
    }
  }, [tab, compId]);

  useEffect(() => {
    if (tab === "standings" || tab === "overview") {
      const qs = standingsSeason ? `?season=${encodeURIComponent(standingsSeason)}` : "";
      fetch(`${API_BASE}/history/standings/${compId}${qs}`)
        .then((r) => r.json())
        .then((d) => {
          setStandings(d);
          if (!standingsSeason && d.season_label) setStandingsSeason(d.season_label);
        })
        .catch(() => setStandings(null));
    }
  }, [tab, compId, standingsSeason]);

  useEffect(() => {
    if (tab === "awards") {
      fetch(`${API_BASE}/history/awards/${awardId}`)
        .then((r) => r.json())
        .then(setAwards)
        .catch(() => setAwards([]));
    }
  }, [tab, awardId]);

  const activeComp = comps.find((c) => c.comp_id === compId);

  const renderStandingsTable = () => (
    <section className="overflow-hidden rounded-xl border border-border-subtle bg-surface shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle bg-subtle px-5 py-4">
        <div>
          <div className="font-mono text-[10px] uppercase tracking-[0.15em] text-text-muted">
            {activeComp?.name ?? compId}
          </div>
          <h2 className="mt-0.5 text-lg font-bold">Table &middot; {standings?.season_label || "—"}</h2>
        </div>
        {standings && standings.available_seasons.length > 0 && (
          <select
            value={standings.season_label}
            onChange={(e) => setStandingsSeason(e.target.value)}
            className="rounded-lg border border-border-subtle bg-subtle px-3 py-1.5 font-mono text-xs text-text-primary"
          >
            {standings.available_seasons.map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
        )}
      </div>
      {!standings || standings.rows.length === 0 ? (
        <div className="px-5 py-12 text-center font-mono text-xs text-text-muted">
          No table recorded for this competition yet. All 40 domestic leagues and continental cups (UCL, UEL, UECL, CAF, AFC, Libertadores, Sudamericana) are selectable above.
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left font-mono text-xs">
            <thead className="border-b border-border-subtle bg-subtle text-[10px] uppercase text-text-muted">
              <tr>
                <th className="w-10 px-3 py-2.5 text-center">#</th>
                <th className="px-3 py-2.5">Team</th>
                <th className="px-2.5 py-2.5 text-right">PL</th>
                <th className="px-2.5 py-2.5 text-right">W</th>
                <th className="px-2.5 py-2.5 text-right">D</th>
                <th className="px-2.5 py-2.5 text-right">L</th>
                <th className="px-2.5 py-2.5 text-right">GD</th>
                <th className="px-4 py-2.5 text-right">PTS</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-subtle">
              {standings.rows.map((r) => (
                <tr key={`${(r as { group?: string }).group ?? ""}-${r.pos}-${r.club_name}`} className={r.pos === 1 ? "bg-subtle font-semibold" : "hover:bg-subtle"}>
                  <td className="px-2 py-2.5">
                    <div className="flex items-center gap-2">
                      <ZoneBar pos={r.pos} total={standings.rows.length} />
                      <span className="tabular-nums text-text-secondary">{r.pos}</span>
                    </div>
                  </td>
                  <td className="px-3 py-2.5 font-sans text-[13.5px] font-medium text-text-primary"><span className="inline-flex items-center gap-2">{lookupClubBadge(r.club_name) && (<img src={lookupClubBadge(r.club_name)!} alt={r.club_name} loading="lazy" className="h-4 w-4 shrink-0 object-contain" />)}<span>{r.club_name}</span>{(r as { group?: string }).group ? (<span className="rounded bg-subtle px-1.5 py-0.5 font-mono text-[9px] text-text-muted">{(r as { group?: string }).group}</span>) : null}</span></td>
                  <td className="px-2.5 py-2.5 text-right tabular-nums text-text-secondary">{r.played}</td>
                  <td className="px-2.5 py-2.5 text-right tabular-nums text-text-secondary">{r.won}</td>
                  <td className="px-2.5 py-2.5 text-right tabular-nums text-text-muted">{r.drawn}</td>
                  <td className="px-2.5 py-2.5 text-right tabular-nums text-text-muted">{r.lost}</td>
                  <td className="px-2.5 py-2.5 text-right tabular-nums text-text-secondary">
                    {r.gd > 0 ? `+${r.gd}` : r.gd}
                  </td>
                  <td className="px-4 py-2.5 text-right font-bold tabular-nums text-text-primary">{r.points}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );

  return (
    <main className="min-h-screen bg-canvas text-text-primary">
      <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-4 border-b border-border-subtle pb-6">
          <div>
            <div className="font-mono text-[11px] uppercase tracking-[0.18em] text-text-muted">
              PitchAtlas Historical Archive &middot; Day 1 (1888) &rarr; 2026/27
            </div>
            <h1 className="mt-1 text-2xl font-bold tracking-tight sm:text-3xl">
              Competitions, Top Scorers &amp; Awards
            </h1>
          </div>
          <Link
            href="/"
            className="rounded-lg border border-border-subtle bg-surface px-3.5 py-2 font-mono text-xs text-text-secondary hover:border-text-primary"
          >
            &larr; World Atlas
          </Link>
        </div>

        {/* Summary Strip */}
        <div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
          {[
            ["Editions", summary.n_editions ?? "—"],
            ["Scorer Rows", summary.n_scorer_rows ?? "—"],
            ["Standings Rows", summary.n_standings_rows ?? "—"],
            ["Verified Portraits", summary.n_portraits_indexed ?? "—"],
          ].map(([k, v]) => (
            <div key={String(k)} className="rounded-xl border border-border-subtle bg-surface px-4 py-3">
              <div className="font-mono text-[10px] uppercase tracking-wider text-text-muted">{k}</div>
              <div className="mt-1 font-mono text-lg font-bold tabular-nums text-text-primary">{String(v)}</div>
            </div>
          ))}
        </div>

        {/* Tabs */}
        <div className="mt-6 flex flex-wrap gap-2">
          {(
            [
              ["overview", "Overview (Table + Scorers)"],
              ["scorers", "Top Scorers"],
              ["standings", "Full Standings"],
              ["champions", "Champions (Day 1)"],
              ["awards", "Ballon d'Or & Awards"],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              onClick={() => setTab(id)}
              className={`rounded-lg px-4 py-2 font-mono text-xs font-semibold transition-colors ${
                tab === id
                  ? "bg-text-primary text-text-inverse"
                  : "border border-border-subtle bg-surface text-text-secondary hover:border-border-strong"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        {/* Competition Selector */}
        {tab !== "awards" && (
          <div className="mt-5 flex flex-wrap items-center gap-2">
            {[
              ["UCL", "Champions League"],
              ["E0", "Premier League"],
              ["SP1", "La Liga"],
              ["I1", "Serie A"],
              ["D1", "Bundesliga"],
              ["F1", "Ligue 1"],
              ["EGY", "Egyptian PL"],
              ["SAU", "Saudi Pro"],
            ].map(([id, lbl]) => (
              <button
                key={id}
                onClick={() => {
                  setCompId(id);
                  setStandingsSeason("");
                }}
                className={`rounded-full px-3.5 py-1.5 text-xs font-medium transition-colors ${
                  compId === id
                    ? "bg-emerald-500 text-black font-bold"
                    : "border border-border-subtle bg-surface text-text-secondary hover:border-border-strong"
                }`}
              >
                {lbl}
              </button>
            ))}

            <select
              value={compId}
              onChange={(e) => {
                setCompId(e.target.value);
                setStandingsSeason("");
              }}
              className="ml-auto rounded-lg border border-border-subtle bg-surface px-3 py-1.5 font-mono text-xs text-text-primary focus:border-text-primary focus:outline-none"
            >
              {comps.map((c) => (
                <option key={c.comp_id} value={c.comp_id}>
                  {c.name} ({c.comp_id} · {c.founded_year}+)
                </option>
              ))}
            </select>
          </div>
        )}

        {/* TAB: OVERVIEW (Reference Side-by-Side Layout) */}
        {tab === "overview" && (
          <div className="mt-5 grid grid-cols-1 gap-6 lg:grid-cols-[1.35fr_1fr]">
            <div>{renderStandingsTable()}</div>
            <div>
              <SeasonLeaderboardCard
                compId={compId}
                title={activeComp?.name ?? compId}
                initialSeason=""
              />
            </div>
          </div>
        )}

        {tab === "scorers" && (
          <div className="mt-5 max-w-2xl">
            <SeasonLeaderboardCard
              compId={compId}
              title={activeComp?.name ?? compId}
              initialSeason=""
            />
          </div>
        )}

        {tab === "standings" && <div className="mt-5">{renderStandingsTable()}</div>}

        {tab === "champions" && (
          <section className="mt-5 overflow-hidden rounded-xl border border-border-subtle bg-surface">
            <div className="border-b border-border-subtle bg-subtle px-5 py-4">
              <h2 className="text-lg font-bold">
                {activeComp?.name ?? compId} &middot; Champions ({editions.length} Seasons)
              </h2>
            </div>
            <div className="divide-y divide-border-subtle">
              {editions.map((ed) => (
                <div key={ed.edition_id} className="flex items-center justify-between px-5 py-3 hover:bg-subtle">
                  <span className="font-mono text-xs font-semibold text-text-muted">{ed.season_label}</span>
                  <span className="text-sm font-semibold text-text-primary">{ed.champion_name || "—"}</span>
                </div>
              ))}
            </div>
          </section>
        )}

        {tab === "awards" && (
          <section className="mt-5 overflow-hidden rounded-xl border border-border-subtle bg-surface">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle bg-subtle px-5 py-4">
              <h2 className="text-lg font-bold">Individual Awards Archive</h2>
              <select
                value={awardId}
                onChange={(e) => setAwardId(e.target.value)}
                className="rounded-lg border border-border-subtle bg-subtle px-3 py-1.5 font-mono text-xs text-text-primary"
              >
                {AWARDS_LIST.map((a) => (
                  <option key={a.id} value={a.id}>{a.label}</option>
                ))}
              </select>
            </div>
            <div className="divide-y divide-border-subtle">
              {awards.map((a) => (
                <div key={`${a.award_id}-${a.year}-${a.player_id}`} className="flex items-center justify-between gap-4 px-5 py-3 hover:bg-subtle">
                  <div className="flex min-w-0 items-center gap-3.5">
                    <span className="w-12 shrink-0 font-mono text-sm font-bold tabular-nums text-text-muted">
                      {a.year}
                    </span>
                    <PlayerPortrait
                      name={a.player_name}
                      src={a.portrait_url}
                      era={a.era}
                      tier={a.portrait_tier}
                      size={44}
                      highlight={a.rank === 1}
                    />
                    <div className="min-w-0">
                      <div className="truncate text-[14.5px] font-semibold text-text-primary">{a.player_name}</div>
                      <div className="truncate text-xs text-text-muted">{a.club_name || "—"}</div>
                    </div>
                  </div>
                  {a.points != null && (
                    <span className="rounded-full bg-subtle px-3 py-0.5 font-mono text-xs font-bold tabular-nums text-text-primary">
                      {a.points}
                    </span>
                  )}
                </div>
              ))}
            </div>
          </section>
        )}
      </div>
    </main>
  );
}
