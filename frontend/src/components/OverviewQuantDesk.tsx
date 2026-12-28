"use client";

import { useMemo, useState } from "react";
import { ClubCrest, LeagueBadge } from "@/components/SportsBadges";

export interface SandboxClub {
  team_id: string;
  team_name: string;
  last_league: string;
  elo: number;
  golo_net: number | null;
}

export interface TelemetryStats {
  topClub: string;
  topClubElo: number;
  bestModel: string;
  bestModelRps: number;
  nMatches: number;
  nClubs: number;
  nLeagues: number;
  nSims: number;
  firewallOk: boolean;
}

function factorial(n: number): number {
  let r = 1;
  for (let i = 2; i <= n; i++) r *= i;
  return r;
}

function poissonPmf(k: number, lam: number): number {
  return (Math.pow(lam, k) * Math.exp(-lam)) / factorial(k);
}

/**
 * Dixon-Coles low-score correlated bivariate Poisson forecast from Elo + Golo Net.
 */
function computeMatchupForecast(home: SandboxClub, away: SandboxClub, neutral: boolean) {
  const hfaElo = neutral ? 0 : 58;
  const eloDiff = home.elo - away.elo + hfaElo;
  const goloDiff = (home.golo_net ?? 0) - (away.golo_net ?? 0);

  // Calibrated baseline goals anchored to 38-league empirical mean (~2.66 goals/match)
  const baseH = neutral ? 1.33 : 1.47;
  const baseA = neutral ? 1.33 : 1.19;
  const strengthShift = eloDiff / 400 + goloDiff * 0.14;

  const lamH = Math.max(0.32, Math.min(3.65, baseH * Math.exp(0.39 * strengthShift)));
  const lamA = Math.max(0.28, Math.min(3.45, baseA * Math.exp(-0.37 * strengthShift)));

  // Dixon-Coles tau correlation parameter for low-scoring outcomes
  const rho = -0.065;
  const maxG = 7;
  const full: number[][] = [];
  let sumAll = 0;

  for (let i = 0; i <= maxG; i++) {
    const row: number[] = [];
    const pH = poissonPmf(i, lamH);
    for (let j = 0; j <= maxG; j++) {
      let p = pH * poissonPmf(j, lamA);
      if (i === 0 && j === 0) p *= Math.max(0.1, 1 - lamH * lamA * rho);
      else if (i === 0 && j === 1) p *= Math.max(0.1, 1 + lamH * rho);
      else if (i === 1 && j === 0) p *= Math.max(0.1, 1 + lamA * rho);
      else if (i === 1 && j === 1) p *= Math.max(0.1, 1 - rho);
      row.push(p);
      sumAll += p;
    }
    full.push(row);
  }

  let pHome = 0;
  let pDraw = 0;
  let pAway = 0;
  let pOver25 = 0;
  let pBtts = 0;
  let maxCell = 0;

  const scorelines: Array<{ h: number; a: number; p: number }> = [];
  const matrix5: number[][] = [];

  for (let i = 0; i <= maxG; i++) {
    if (i < 5) matrix5.push([]);
    for (let j = 0; j <= maxG; j++) {
      const p = full[i][j] / (sumAll || 1);
      if (i > j) pHome += p;
      else if (i === j) pDraw += p;
      else pAway += p;
      if (i + j >= 3) pOver25 += p;
      if (i >= 1 && j >= 1) pBtts += p;
      if (i < 5 && j < 5) {
        matrix5[i].push(p);
        if (p > maxCell) maxCell = p;
      }
      scorelines.push({ h: i, a: j, p });
    }
  }

  scorelines.sort((a, b) => b.p - a.p);

  return {
    lamH,
    lamA,
    eloDiff,
    pHome,
    pDraw,
    pAway,
    pOver25,
    pBtts,
    matrix5,
    maxCell,
    topScores: scorelines.slice(0, 4),
  };
}

export function QuantTelemetryTape({ stats }: { stats: TelemetryStats }) {
  const items = [
    { label: "WORLD #1", value: `${stats.topClub} · ${stats.topClubElo.toFixed(0)} ELO` },
    { label: "ARENA #1", value: `${stats.bestModel} · RPS ${stats.bestModelRps.toFixed(4)}` },
    { label: "CORPUS", value: `${stats.nMatches.toLocaleString("en-US")} MATCHES / ${stats.nLeagues} LEAGUES` },
    { label: "CLUBS INDEXED", value: stats.nClubs.toLocaleString("en-US") },
    { label: "MONTE CARLO", value: `${stats.nSims.toLocaleString("en-US")} PATHS / LEAGUE` },
    { label: "LEAKAGE GUARD", value: stats.firewallOk ? "5/5 VERIFIED" : "CHECK PENDING" },
  ];

  return (
    <div className="border-b border-border-subtle bg-canvas">
      <div className="mx-auto flex max-w-[1440px] items-center gap-5 overflow-x-auto px-4 py-2 font-mono text-[10.5px] md:px-6">
        <span className="inline-flex shrink-0 items-center gap-1.5 font-bold uppercase tracking-[0.16em] text-text-primary">
          <span className="h-1.5 w-1.5 rounded-full bg-text-primary animate-pulse" aria-hidden="true" />
          DESK FEED
        </span>
        <span className="h-3 w-px shrink-0 bg-border-subtle" aria-hidden="true" />
        <div className="flex items-center gap-6 whitespace-nowrap">
          {items.map((it) => (
            <div key={it.label} className="inline-flex items-center gap-2">
              <span className="uppercase tracking-[0.12em] text-text-muted">{it.label}</span>
              <span className="num font-semibold text-text-primary">{it.value}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export function MatchupSandbox({ clubs }: { clubs: SandboxClub[] }) {
  const [homeIdx, setHomeIdx] = useState(0);
  const [awayIdx, setAwayIdx] = useState(clubs.length > 1 ? 1 : 0);
  const [neutral, setNeutral] = useState(false);
  const [filterQ, setFilterQ] = useState("");

  const filteredClubs = useMemo(() => {
    const q = filterQ.trim().toLowerCase();
    if (!q) return clubs;
    return clubs.filter(
      (c) =>
        c.team_name.toLowerCase().includes(q) ||
        c.last_league.toLowerCase().includes(q)
    );
  }, [clubs, filterQ]);

  const home = clubs[homeIdx] ?? clubs[0];
  const away = clubs[awayIdx] ?? clubs[1] ?? clubs[0];

  const fc = useMemo(() => {
    if (!home || !away) return null;
    return computeMatchupForecast(home, away, neutral);
  }, [home, away, neutral]);

  if (!home || !away || !fc) return null;

  const swapClubs = () => {
    setHomeIdx(awayIdx);
    setAwayIdx(homeIdx);
  };

  return (
    <section className="mt-10 border-t-2 border-border-strong pt-4">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="font-mono text-[10px] font-semibold uppercase tracking-[0.16em] text-text-muted">
            Interactive Dixon-Coles / Bivariate Poisson Engine
          </div>
          <h2 className="mt-0.5 font-display text-lg font-bold text-text-primary">
            Instant Matchup Sandbox &amp; 5&times;5 Scoreline Matrix
          </h2>
          <p className="text-xs text-text-secondary">
            Pick any two indexed clubs to simulate exact scoreline probabilities, expected goals, and venue effect in real time.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={filterQ}
            onChange={(e) => setFilterQ(e.target.value)}
            placeholder="Filter club list..."
            aria-label="Filter clubs in matchup sandbox"
            className="h-8 w-44 rounded-md border border-border-subtle bg-canvas px-2.5 font-mono text-[11px] text-text-primary placeholder:text-text-muted focus:border-border-focus focus:outline-none"
          />
          <button
            type="button"
            onClick={() => setNeutral((v) => !v)}
            className={`h-8 rounded-md border px-2.5 font-mono text-[11px] font-semibold transition-colors ${
              neutral
                ? "border-text-primary bg-text-primary text-text-inverse"
                : "border-border-subtle bg-surface text-text-secondary hover:border-border-strong hover:text-text-primary"
            }`}
          >
            {neutral ? "Venue: Neutral" : "Venue: Home (+58 Elo)"}
          </button>
          <button
            type="button"
            onClick={swapClubs}
            className="h-8 rounded-md border border-border-subtle bg-surface px-2.5 font-mono text-[11px] font-semibold text-text-secondary transition-colors hover:border-border-strong hover:text-text-primary"
          >
            &harr; Swap
          </button>
        </div>
      </div>

      <div className="grid gap-5 lg:grid-cols-[1.08fr_0.92fr]">
        {/* Left: Club Pickers + H/D/A Probability Strip + Expected Goals */}
        <div className="rounded-xl border border-border-subtle bg-surface p-4 md:p-5">
          <div className="grid gap-3 sm:grid-cols-2">
            {/* Home Club */}
            <div className="rounded-lg border border-border-subtle bg-canvas p-3">
              <div className="mb-2 flex items-center justify-between font-mono text-[10px] uppercase tracking-[0.14em] text-text-muted">
                <span>{neutral ? "Side A" : "Home Side"}</span>
                <LeagueBadge code={home.last_league} compact />
              </div>
              <div className="flex items-center gap-2.5">
                <ClubCrest name={home.team_name} size={32} />
                <div className="min-w-0 flex-1">
                  <select
                    aria-label="Select home club"
                    value={homeIdx}
                    onChange={(e) => setHomeIdx(Number(e.target.value))}
                    className="w-full truncate rounded border border-border-subtle bg-surface px-2 py-1 text-xs font-semibold text-text-primary focus:border-border-focus focus:outline-none"
                  >
                    {filteredClubs.map((c, _optIdx) => {
                      const _refIdx = clubs.indexOf(c);
                      const realIdx = _refIdx >= 0 ? _refIdx : clubs.findIndex((x) => x.team_id === c.team_id && x.team_name === c.team_name && x.last_league === c.last_league);
                      const _optKey = `${c.team_id || "noid"}::${c.last_league || "lg"}::${c.team_name || "club"}::${realIdx >= 0 ? realIdx : _optIdx}`;
                      return (
                        <option key={_optKey} value={realIdx}>
                          {c.team_name} ({c.last_league}) — {c.elo.toFixed(0)}
                        </option>
                      );
                    })}
                  </select>
                  <div className="mt-1.5 flex items-center justify-between font-mono text-[11px]">
                    <span className="text-text-muted">Elo</span>
                    <span className="num font-bold text-text-primary">{home.elo.toFixed(1)}</span>
                  </div>
                </div>
              </div>
            </div>

            {/* Away Club */}
            <div className="rounded-lg border border-border-subtle bg-canvas p-3">
              <div className="mb-2 flex items-center justify-between font-mono text-[10px] uppercase tracking-[0.14em] text-text-muted">
                <span>{neutral ? "Side B" : "Away Side"}</span>
                <LeagueBadge code={away.last_league} compact />
              </div>
              <div className="flex items-center gap-2.5">
                <ClubCrest name={away.team_name} size={32} />
                <div className="min-w-0 flex-1">
                  <select
                    aria-label="Select away club"
                    value={awayIdx}
                    onChange={(e) => setAwayIdx(Number(e.target.value))}
                    className="w-full truncate rounded border border-border-subtle bg-surface px-2 py-1 text-xs font-semibold text-text-primary focus:border-border-focus focus:outline-none"
                  >
                    {filteredClubs.map((c, _optIdx) => {
                      const _refIdx = clubs.indexOf(c);
                      const realIdx = _refIdx >= 0 ? _refIdx : clubs.findIndex((x) => x.team_id === c.team_id && x.team_name === c.team_name && x.last_league === c.last_league);
                      const _optKey = `${c.team_id || "noid"}::${c.last_league || "lg"}::${c.team_name || "club"}::${realIdx >= 0 ? realIdx : _optIdx}`;
                      return (
                        <option key={_optKey} value={realIdx}>
                          {c.team_name} ({c.last_league}) — {c.elo.toFixed(0)}
                        </option>
                      );
                    })}
                  </select>
                  <div className="mt-1.5 flex items-center justify-between font-mono text-[11px]">
                    <span className="text-text-muted">Elo</span>
                    <span className="num font-bold text-text-primary">{away.elo.toFixed(1)}</span>
                  </div>
                </div>
              </div>
            </div>
          </div>

          {/* 1X2 Probability Distribution */}
          <div className="mt-5">
            <div className="mb-1.5 grid grid-cols-3 font-mono text-xs">
              <div>
                <span className="text-[10px] uppercase tracking-wider text-text-muted">Home Win</span>
                <div className="num text-lg font-bold text-text-primary">
                  {(fc.pHome * 100).toFixed(1)}%
                </div>
              </div>
              <div className="text-center">
                <span className="text-[10px] uppercase tracking-wider text-text-muted">Draw</span>
                <div className="num text-lg font-bold text-text-secondary">
                  {(fc.pDraw * 100).toFixed(1)}%
                </div>
              </div>
              <div className="text-right">
                <span className="text-[10px] uppercase tracking-wider text-text-muted">Away Win</span>
                <div className="num text-lg font-bold text-text-primary">
                  {(fc.pAway * 100).toFixed(1)}%
                </div>
              </div>
            </div>

            <div className="flex h-2.5 w-full overflow-hidden rounded-full border border-border-subtle bg-canvas">
              <div
                className="h-full bg-text-primary transition-all duration-300"
                style={{ width: `${(fc.pHome * 100).toFixed(2)}%` }}
                title={`Home ${(fc.pHome * 100).toFixed(1)}%`}
              />
              <div
                className="h-full bg-border-strong transition-all duration-300"
                style={{ width: `${(fc.pDraw * 100).toFixed(2)}%` }}
                title={`Draw ${(fc.pDraw * 100).toFixed(1)}%`}
              />
              <div
                className="h-full bg-text-secondary/50 transition-all duration-300"
                style={{ width: `${(fc.pAway * 100).toFixed(2)}%` }}
                title={`Away ${(fc.pAway * 100).toFixed(1)}%`}
              />
            </div>
          </div>

          {/* Derived Quant Metrics */}
          <div className="mt-5 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
            <div className="rounded-lg border border-border-subtle bg-canvas px-3 py-2">
              <div className="font-mono text-[10px] uppercase tracking-wider text-text-muted">xG Projection</div>
              <div className="num mt-0.5 font-mono text-sm font-bold text-text-primary">
                {fc.lamH.toFixed(2)} &ndash; {fc.lamA.toFixed(2)}
              </div>
            </div>
            <div className="rounded-lg border border-border-subtle bg-canvas px-3 py-2">
              <div className="font-mono text-[10px] uppercase tracking-wider text-text-muted">Eff. &Delta;Elo</div>
              <div className="num mt-0.5 font-mono text-sm font-bold text-text-primary">
                {fc.eloDiff >= 0 ? `+${fc.eloDiff.toFixed(0)}` : fc.eloDiff.toFixed(0)}
              </div>
            </div>
            <div className="rounded-lg border border-border-subtle bg-canvas px-3 py-2">
              <div className="font-mono text-[10px] uppercase tracking-wider text-text-muted">Over 2.5 Goals</div>
              <div className="num mt-0.5 font-mono text-sm font-bold text-text-primary">
                {(fc.pOver25 * 100).toFixed(1)}%
              </div>
            </div>
            <div className="rounded-lg border border-border-subtle bg-canvas px-3 py-2">
              <div className="font-mono text-[10px] uppercase tracking-wider text-text-muted">Both Score (BTTS)</div>
              <div className="num mt-0.5 font-mono text-sm font-bold text-text-primary">
                {(fc.pBtts * 100).toFixed(1)}%
              </div>
            </div>
          </div>

          {/* Most Likely Exact Scorelines */}
          <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-border-subtle pt-3 font-mono text-[11px]">
            <span className="uppercase tracking-wider text-text-muted">Peak Scorelines:</span>
            {fc.topScores.map((s, idx) => (
              <span
                key={`${s.h}-${s.a}`}
                className={`num inline-flex items-center gap-1.5 rounded border px-2 py-0.5 ${
                  idx === 0
                    ? "border-text-primary bg-text-primary font-bold text-text-inverse"
                    : "border-border-subtle bg-canvas text-text-primary"
                }`}
              >
                <span>{s.h}&ndash;{s.a}</span>
                <span className="opacity-80">{(s.p * 100).toFixed(1)}%</span>
              </span>
            ))}
          </div>
        </div>

        {/* Right: 5x5 Monochrome Scoreline Probability Heatmap */}
        <div className="rounded-xl border border-border-subtle bg-surface p-4 md:p-5">
          <div className="mb-3 flex items-center justify-between gap-2">
            <div>
              <div className="font-mono text-[10px] uppercase tracking-[0.14em] text-text-muted">
                Exact Score Probability Grid
              </div>
              <div className="text-xs font-semibold text-text-primary">
                Rows: {home.team_name} &middot; Cols: {away.team_name}
              </div>
            </div>
            <span className="rounded border border-border-subtle bg-canvas px-2 py-0.5 font-mono text-[10px] text-text-muted">
              &rho; = -0.065 DC
            </span>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full border-separate border-spacing-1 font-mono text-[11px]">
              <thead>
                <tr>
                  <th className="w-10 py-1 text-left text-[10px] font-medium text-text-muted">H \ A</th>
                  {[0, 1, 2, 3, 4].map((a) => (
                    <th key={a} className="py-1 text-center text-[10px] font-semibold text-text-secondary">
                      {a}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {fc.matrix5.map((row, h) => (
                  <tr key={h}>
                    <td className="py-1 text-left text-[10px] font-semibold text-text-secondary">{h}</td>
                    {row.map((prob, a) => {
                      const ratio = fc.maxCell > 0 ? prob / fc.maxCell : 0;
                      const isPeak = prob === fc.maxCell;
                      const opacity = Math.max(0.06, Math.min(0.92, ratio * 0.85));
                      return (
                        <td
                          key={a}
                          title={`${home.team_name} ${h} - ${a} ${away.team_name}: ${(prob * 100).toFixed(2)}%`}
                          className={`num relative h-10 rounded text-center transition-transform hover:scale-[1.03] ${
                            isPeak ? "ring-1 ring-text-primary" : "border border-border-subtle/70"
                          }`}
                          style={{
                            backgroundColor: isPeak
                              ? "var(--text-primary)"
                              : `color-mix(in srgb, var(--text-primary) ${Math.round(opacity * 28)}%, var(--bg-canvas))`,
                            color: isPeak ? "var(--text-inverse)" : "var(--text-primary)",
                          }}
                        >
                          <div className="text-[11px] font-bold leading-none">
                            {(prob * 100).toFixed(1)}%
                          </div>
                          <div className="mt-0.5 text-[9px] opacity-65">
                            {h}&ndash;{a}
                          </div>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </section>
  );
}
