"use client";
/* eslint-disable @next/next/no-img-element */

import { useEffect, useState } from "react";
import { PlayerPortrait } from "./PlayerPortrait";
import { resolveClubBadge } from "@/lib/clubBadgeLookup";
import { API_BASE_URL as API_BASE } from "@/lib/config";

interface ScorerRow {
  rank: number;
  player_id: string;
  player_name: string;
  club_name: string;
  goals: number | null;
  assists?: number | null;
  matches?: number | null;
  portrait_url?: string | null;
  portrait_tier?: string;
  era?: string;
}

interface ScorersPayload {
  comp_id: string;
  season_label: string;
  available_seasons: string[];
  rows: ScorerRow[];
}

function ClubMiniBadge({ name }: { name: string }) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const badgeSrc = resolveClubBadge(name);
  const initials = name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase() ?? "")
    .join("");

  if (!name) return null;
  return badgeSrc && failedSrc !== badgeSrc ? (
    <img
      src={badgeSrc}
      alt={name}
      onError={() => setFailedSrc(badgeSrc)}
      className="h-4 w-4 shrink-0 rounded-full object-contain"
    />
  ) : (
    <span className="inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-[#2a2a2a] font-mono text-[8px] font-bold text-neutral-300">
      {initials || "•"}
    </span>
  );
}

export function SeasonLeaderboardCard({
  compId = "UCL",
  title = "UEFA Champions League",
  initialSeason = "",
}: {
  compId?: string;
  title?: string;
  initialSeason?: string;
}) {
  const [selection, setSelection] = useState<{
    compId: string;
    initialSeason: string;
    season: string;
  } | null>(null);

  const season =
    selection && selection.compId === compId && selection.initialSeason === initialSeason
      ? selection.season
      : initialSeason;

  const requestKey = `${compId}::${season}`;
  const [result, setResult] = useState<{
    key: string;
    data: ScorersPayload | null;
  } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const qs = season ? `?season=${encodeURIComponent(season)}` : "";
    fetch(`${API_BASE}/history/scorers/${compId}${qs}`, { signal: controller.signal })
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json() as Promise<ScorersPayload>;
      })
      .then((json) => {
        if (!controller.signal.aborted) {
          setResult({ key: requestKey, data: json });
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setResult({ key: requestKey, data: null });
        }
      });
    return () => {
      controller.abort();
    };
  }, [compId, season, requestKey]);

  const loading = result?.key !== requestKey;
  const data = result?.key === requestKey ? result.data : null;
  const displayedSeason = data?.season_label || season;

  return (
    <section className="overflow-hidden rounded-2xl border border-[#2a2a2a] bg-[#161616] shadow-2xl">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#252525] bg-[#1c1c1c] px-5 py-4">
        <div>
          <div className="font-mono text-[10px] font-semibold uppercase tracking-[0.15em] text-neutral-400">
            {title} &middot; {displayedSeason || "Latest"}
          </div>
          <h2 className="mt-0.5 text-lg font-bold tracking-tight text-white">Top scorers</h2>
        </div>

        <select
          aria-label="Select season"
          value={displayedSeason}
          onChange={(e) => setSelection({ compId, initialSeason, season: e.target.value })}
          className="rounded-lg border border-[#383838] bg-[#111111] px-3 py-1.5 font-mono text-xs font-semibold text-white focus:border-white focus:outline-none"
        >
          {(data?.available_seasons ?? []).map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>
      </div>

      <div className="grid grid-cols-[38px_1fr_56px_68px] items-center border-b border-[#232323] bg-[#131313] px-5 py-2 font-mono text-[10px] font-semibold uppercase tracking-wider text-neutral-500">
        <span className="text-center">#</span>
        <span>Player</span>
        <span className="text-right">MP</span>
        <span className="text-right">Goals</span>
      </div>

      <div className="divide-y divide-[#232323]">
        {loading ? (
          <div className="px-5 py-12 text-center font-mono text-xs text-neutral-400">
            Loading verified portraits &amp; leaderboard...
          </div>
        ) : !data || data.rows.length === 0 ? (
          <div className="px-5 py-12 text-center font-mono text-xs text-neutral-400">
            No scorer rows indexed yet for {compId} {season}.
          </div>
        ) : (
          data.rows.map((row) => {
            const isLeader = row.rank === 1;
            return (
              <div
                key={`${row.player_id}-${row.rank}`}
                className={`grid grid-cols-[38px_1fr_56px_68px] items-center gap-2 px-5 py-3 transition-colors hover:bg-[#202020] ${
                  isLeader ? "bg-[#1e1e1e]" : ""
                }`}
              >
                <span
                  className={`text-center font-mono text-sm font-bold tabular-nums ${
                    isLeader ? "text-white" : "text-neutral-500"
                  }`}
                >
                  {row.rank}
                </span>

                <div className="flex min-w-0 items-center gap-3.5">
                  <PlayerPortrait
                    name={row.player_name}
                    src={row.portrait_url}
                    era={row.era}
                    tier={row.portrait_tier}
                    size={44}
                    highlight={isLeader}
                  />
                  <div className="min-w-0">
                    <div className="truncate text-[14.5px] font-semibold text-white">
                      {row.player_name}
                    </div>
                    <div className="mt-0.5 flex items-center gap-1.5 text-xs text-neutral-400">
                      <ClubMiniBadge name={row.club_name} />
                      <span className="truncate">{row.club_name || "—"}</span>
                    </div>
                  </div>
                </div>

                <span className="text-right font-mono text-xs tabular-nums text-neutral-400">
                  {row.matches ?? "—"}
                </span>

                <div className="text-right">
                  <span
                    className={`inline-flex min-w-[34px] items-center justify-center rounded-full px-2.5 py-0.5 font-mono text-sm font-bold tabular-nums ${
                      isLeader
                        ? "bg-emerald-500 text-black"
                        : "bg-[#242424] text-white"
                    }`}
                  >
                    {row.goals ?? "—"}
                  </span>
                </div>
              </div>
            );
          })
        )}
      </div>
    </section>
  );
}
