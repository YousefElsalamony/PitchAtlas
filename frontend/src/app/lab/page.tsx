"use client";

import { useEffect, useMemo, useState } from "react";
import { CLUB_BADGE_MAP as CLUB_BADGE_MAP } from "@/lib/badgeManifest";

interface JusticeRow {
  league_code: string;
  league_name: string;
  country: string;
  team: string;
  played: number;
  pts: number;
  gf: number;
  ga: number;
  gd: number;
  xpts: number;
  luck_delta: number;
  luck_per_game: number;
  verdict: string;
  elo: number;
  x_rank?: number;
}

interface SosRow {
  team: string;
  rank: number;
  pts: number;
  played: number;
  remaining: number;
  my_elo: number;
  avg_opp_elo: number;
  expected_rem_ppg: number;
  projected_final_pts: number;
  tier: string;
  toughest_5: { opp: string; venue: string; elo: number }[];
}

interface SeedTeam {
  seed: number;
  name: string;
  elo: number;
  league_pts?: number;
  win_rate?: number;
}

interface ScoutPlayer {
  name: string;
  club: string;
  league: string;
  pos: string;
  age: number;
  nation: string;
  live_2026_27_goals: string | null;
  axes: {
    scoring: number;
    creativity: number;
    progression: number;
    shooting: number;
    pressing: number;
    big_game: number;
  };
}

interface LabPayload {
  generated_at: string;
  league_list: { code: string; name: string; country: string }[];
  justice_by_league: Record<string, JusticeRow[]>;
  global_overperformers: JusticeRow[];
  global_underperformers: JusticeRow[];
  sos_by_league: Record<string, SosRow[]>;
  ucl_knockout_seeds: SeedTeam[];
  world_cup_knockout_seeds: SeedTeam[];
  scout_players: ScoutPlayer[];
}

type LabTab = "justice" | "sos" | "knockout" | "scouting";

const AXES_DEF: { key: keyof ScoutPlayer["axes"]; label: string }[] = [
  { key: "scoring", label: "Goal Threat" },
  { key: "creativity", label: "Creativity & xA" },
  { key: "progression", label: "Ball Progression" },
  { key: "shooting", label: "Shot Volume" },
  { key: "pressing", label: "Pressing & Duels" },
  { key: "big_game", label: "Big-Game Impact" },
];

function normKey(s: string): string {
  return s
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/&/g, " and ")
    .replace(/[^a-z0-9\s]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function Crest({ name }: { name: string }) {
  const src = CLUB_BADGE_MAP[normKey(name)];
  if (!src) {
    return (
      <span className="inline-flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full border border-border-subtle bg-canvas font-mono text-[9px] font-bold text-text-muted">
        {name.slice(0, 2).toUpperCase()}
      </span>
    );
  }
  return (
    /* eslint-disable-next-line @next/next/no-img-element */
    <img src={src} alt={name} width={18} height={18} loading="lazy" className="h-[18px] w-[18px] shrink-0 object-contain" />
  );
}

function cosineSim(a: ScoutPlayer["axes"], b: ScoutPlayer["axes"]): number {
  const va = AXES_DEF.map((x) => a[x.key]);
  const vb = AXES_DEF.map((x) => b[x.key]);
  let dot = 0;
  let na = 0;
  let nb = 0;
  for (let i = 0; i < va.length; i++) {
    dot += va[i] * vb[i];
    na += va[i] * va[i];
    nb += vb[i] * vb[i];
  }
  return na && nb ? (dot / (Math.sqrt(na) * Math.sqrt(nb))) * 100 : 0;
}

interface KnockoutProb {
  seed: number;
  name: string;
  elo: number;
  qf: number;
  sf: number;
  final: number;
  champ: number;
}

function runBracketMonteCarlo(seeds: SeedTeam[], nSims: number, upsetBoost: number): KnockoutProb[] {
  if (seeds.length < 16) return [];
  const orderIdx = [0, 15, 7, 8, 4, 11, 3, 12, 5, 10, 2, 13, 6, 9, 1, 14];
  const bracket = orderIdx.map((i) => seeds[i]);
  const qf = new Array<number>(16).fill(0);
  const sf = new Array<number>(16).fill(0);
  const fn = new Array<number>(16).fill(0);
  const ch = new Array<number>(16).fill(0);

  let st = 20261227 + Math.round(upsetBoost * 997);
  const rand = () => {
    st |= 0;
    st = (st + 0x6d2b79f5) | 0;
    let t = Math.imul(st ^ (st >>> 15), 1 | st);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };

  const scale = 400 + upsetBoost * 240;
  const playMatch = (ia: number, ib: number): number => {
    const pA = 1 / (1 + Math.pow(10, (bracket[ib].elo - bracket[ia].elo) / scale));
    return rand() < pA ? ia : ib;
  };

  for (let s = 0; s < nSims; s++) {
    const r8: number[] = [];
    for (let i = 0; i < 16; i += 2) {
      const w = playMatch(i, i + 1);
      qf[w]++;
      r8.push(w);
    }
    const r4: number[] = [];
    for (let i = 0; i < 8; i += 2) {
      const w = playMatch(r8[i], r8[i + 1]);
      sf[w]++;
      r4.push(w);
    }
    const r2: number[] = [];
    for (let i = 0; i < 4; i += 2) {
      const w = playMatch(r4[i], r4[i + 1]);
      fn[w]++;
      r2.push(w);
    }
    const champ = playMatch(r2[0], r2[1]);
    ch[champ]++;
  }

  return bracket
    .map((t, i) => ({
      seed: t.seed,
      name: t.name,
      elo: t.elo,
      qf: (qf[i] / nSims) * 100,
      sf: (sf[i] / nSims) * 100,
      final: (fn[i] / nSims) * 100,
      champ: (ch[i] / nSims) * 100,
    }))
    .sort((a, b) => b.champ - a.champ || b.final - a.final);
}

function DualRadarSvg({ pA, pB }: { pA: ScoutPlayer; pB: ScoutPlayer }) {
  const cx = 160;
  const cy = 155;
  const rMax = 108;
  const n = AXES_DEF.length;

  const pt = (idx: number, val: number) => {
    const ang = -Math.PI / 2 + (idx * 2 * Math.PI) / n;
    const rad = (val / 100) * rMax;
    return [cx + rad * Math.cos(ang), cy + rad * Math.sin(ang)] as const;
  };

  const poly = (p: ScoutPlayer) =>
    AXES_DEF.map((ax, i) => {
      const [x, y] = pt(i, p.axes[ax.key]);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(" ");

  return (
    <svg viewBox="0 0 320 310" className="mx-auto w-full max-w-[360px]">
      {[25, 50, 75, 100].map((ring) => (
        <polygon
          key={ring}
          points={AXES_DEF.map((_, i) => {
            const [x, y] = pt(i, ring);
            return `${x.toFixed(1)},${y.toFixed(1)}`;
          }).join(" ")}
          fill="none"
          stroke="currentColor"
          strokeOpacity={ring === 100 ? 0.25 : 0.12}
          strokeWidth={1}
        />
      ))}
      {AXES_DEF.map((ax, i) => {
        const [x2, y2] = pt(i, 100);
        const [lx, ly] = pt(i, 121);
        return (
          <g key={ax.key}>
            <line x1={cx} y1={cy} x2={x2} y2={y2} stroke="currentColor" strokeOpacity={0.14} strokeWidth={1} />
            <text
              x={lx}
              y={ly}
              textAnchor="middle"
              dominantBaseline="middle"
              className="fill-text-secondary font-mono text-[9px] font-semibold"
            >
              {ax.label}
            </text>
          </g>
        );
      })}
      <polygon points={poly(pA)} fill="#0d9488" fillOpacity={0.25} stroke="#0d9488" strokeWidth={2.2} />
      <polygon points={poly(pB)} fill="#e11d48" fillOpacity={0.22} stroke="#e11d48" strokeWidth={2.2} />
      {AXES_DEF.map((ax, i) => {
        const [xa, ya] = pt(i, pA.axes[ax.key]);
        const [xb, yb] = pt(i, pB.axes[ax.key]);
        return (
          <g key={`dots-${ax.key}`}>
            <circle cx={xa} cy={ya} r={3.2} fill="#0d9488" />
            <circle cx={xb} cy={yb} r={3.2} fill="#e11d48" />
          </g>
        );
      })}
    </svg>
  );
}

export default function AnalyticsLabPage() {
  const [data, setData] = useState<LabPayload | null>(null);
  const [tab, setTab] = useState<LabTab>("justice");
  const [league, setLeague] = useState("E0");
  const [bracketMode, setBracketMode] = useState<"ucl" | "wc">("ucl");
  const [upsetChaos, setUpsetChaos] = useState(0);
  const [playerAName, setPlayerAName] = useState("Mohamed Salah");
  const [playerBName, setPlayerBName] = useState("Lamine Yamal");

  useEffect(() => {
    let cancelled = false;
    fetch("/data/analytics_lab_payload.json")
      .then((r) => (r.ok ? r.json() : null))
      .then((d: LabPayload | null) => {
        if (!cancelled && d) {
          setData(d);
          if (!d.justice_by_league["E0"] && d.league_list.length > 0) {
            setLeague(d.league_list[0].code);
          }
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  const justiceRows = useMemo(() => data?.justice_by_league[league] ?? [], [data, league]);
  const sosRows = useMemo(() => data?.sos_by_league[league] ?? [], [data, league]);

  const knockoutResults = useMemo(() => {
    const seeds = bracketMode === "ucl" ? data?.ucl_knockout_seeds ?? [] : data?.world_cup_knockout_seeds ?? [];
    return runBracketMonteCarlo(seeds, 10000, upsetChaos);
  }, [data, bracketMode, upsetChaos]);

  const players = useMemo(() => data?.scout_players ?? [], [data]);
  const playerA = useMemo(
    () => players.find((p) => p.name === playerAName) ?? players[0] ?? null,
    [players, playerAName],
  );
  const playerB = useMemo(
    () => players.find((p) => p.name === playerBName) ?? players[1] ?? null,
    [players, playerBName],
  );

  const similarToA = useMemo(() => {
    if (!playerA) return [];
    return players
      .filter((p) => p.name !== playerA.name)
      .map((p) => ({ player: p, similarity: cosineSim(playerA.axes, p.axes) }))
      .sort((a, b) => b.similarity - a.similarity)
      .slice(0, 5);
  }, [players, playerA]);

  return (
    <main className="mx-auto max-w-7xl space-y-6 px-4 py-8 sm:px-6">
      <div className="space-y-2 border-b border-border-subtle pb-5">
        <div className="font-mono text-[11px] font-semibold uppercase tracking-[0.14em] text-accent">
          PitchAtlas Quantitative Intelligence Suite
        </div>
        <h1 className="text-3xl font-bold tracking-tight text-text-primary sm:text-4xl">
          Football Analytics Lab
        </h1>
        <p className="max-w-3xl text-sm text-text-secondary">
          Four advanced analytical engines built on top of our 40-league unified archive, live 2026/27 standings,
          global club &amp; nation Elo ratings, and player telemetry:
          <span className="font-semibold text-text-primary"> Pythagorean xPts Justice</span>,
          <span className="font-semibold text-text-primary"> Remaining Schedule Difficulty (SOS)</span>,
          <span className="font-semibold text-text-primary"> 10,000-Run Knockout Bracket Simulator</span>, and
          <span className="font-semibold text-text-primary"> Player Scouting Cosine-Similarity Radar</span>.
        </p>
      </div>

      <div className="flex flex-wrap gap-2 border-b border-border-subtle pb-3">
        {(
          [
            { id: "justice", label: "1. xPts Justice & Luck Audit" },
            { id: "sos", label: "2. Run-In Fixture Difficulty (SOS)" },
            { id: "knockout", label: "3. UCL & World Cup 10k Bracket Sim" },
            { id: "scouting", label: "4. Player Scouting Radar & Similarity" },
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

      {tab === "justice" && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
            <div className="rounded-xl border border-border-subtle bg-surface p-4">
              <div className="flex items-center justify-between border-b border-border-subtle pb-2">
                <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-rose-600">
                  Global Top Overperformers (Due for Regression)
                </h2>
                <span className="font-mono text-[10px] text-text-muted">Pts &minus; xPts</span>
              </div>
              <div className="mt-2 divide-y divide-border-subtle">
                {(data?.global_overperformers ?? []).slice(0, 7).map((r) => (
                  <div key={`${r.league_code}-${r.team}`} className="flex items-center justify-between py-2 text-xs">
                    <span className="inline-flex items-center gap-2 font-semibold text-text-primary">
                      <Crest name={r.team} />
                      <span>{r.team}</span>
                      <span className="rounded bg-canvas px-1.5 py-0.5 font-mono text-[10px] text-text-muted">
                        {r.league_code}
                      </span>
                    </span>
                    <span className="num font-mono text-xs">
                      <span className="text-text-muted">{r.pts} vs {r.xpts} xPts</span>{" "}
                      <span className="ml-1.5 font-bold text-rose-600">+{r.luck_delta.toFixed(1)}</span>
                    </span>
                  </div>
                ))}
              </div>
            </div>

            <div className="rounded-xl border border-border-subtle bg-surface p-4">
              <div className="flex items-center justify-between border-b border-border-subtle pb-2">
                <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-emerald-600">
                  Global Most Unlucky Clubs (Buy-Low / Surge Candidates)
                </h2>
                <span className="font-mono text-[10px] text-text-muted">Pts &minus; xPts</span>
              </div>
              <div className="mt-2 divide-y divide-border-subtle">
                {(data?.global_underperformers ?? []).slice(0, 7).map((r) => (
                  <div key={`${r.league_code}-${r.team}`} className="flex items-center justify-between py-2 text-xs">
                    <span className="inline-flex items-center gap-2 font-semibold text-text-primary">
                      <Crest name={r.team} />
                      <span>{r.team}</span>
                      <span className="rounded bg-canvas px-1.5 py-0.5 font-mono text-[10px] text-text-muted">
                        {r.league_code}
                      </span>
                    </span>
                    <span className="num font-mono text-xs">
                      <span className="text-text-muted">{r.pts} vs {r.xpts} xPts</span>{" "}
                      <span className="ml-1.5 font-bold text-emerald-600">{r.luck_delta.toFixed(1)}</span>
                    </span>
                  </div>
                ))}
              </div>
            </div>
          </div>

          <div className="overflow-hidden rounded-xl border border-border-subtle bg-surface">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle px-4 py-3">
              <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-text-primary">
                League Justice Table (Sorted by Pythagorean xPts)
              </h2>
              <select
                value={league}
                onChange={(e) => setLeague(e.target.value)}
                className="rounded-lg border border-border-strong bg-canvas px-3 py-1.5 font-mono text-xs text-text-primary"
              >
                {(data?.league_list ?? []).map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.name} ({l.country})
                  </option>
                ))}
              </select>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-border-subtle bg-canvas font-mono text-[10px] uppercase text-text-muted">
                    <th className="px-3 py-2">xRank</th>
                    <th className="px-3 py-2">Club</th>
                    <th className="px-2 py-2 text-right">P</th>
                    <th className="px-2 py-2 text-right">GF:GA</th>
                    <th className="px-2 py-2 text-right">Actual Pts</th>
                    <th className="px-2 py-2 text-right">Pyth xPts</th>
                    <th className="px-3 py-2 text-right">Luck Delta</th>
                    <th className="px-3 py-2">Verdict</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border-subtle">
                  {justiceRows.map((r) => (
                    <tr key={r.team} className="hover:bg-canvas/60">
                      <td className="num px-3 py-2 font-mono text-text-muted">{r.x_rank}</td>
                      <td className="px-3 py-2 font-semibold text-text-primary">
                        <span className="inline-flex items-center gap-2">
                          <Crest name={r.team} />
                          <span>{r.team}</span>
                        </span>
                      </td>
                      <td className="num px-2 py-2 text-right text-text-muted">{r.played}</td>
                      <td className="num px-2 py-2 text-right font-mono text-text-secondary">
                        {r.gf}:{r.ga}
                      </td>
                      <td className="num px-2 py-2 text-right font-mono font-semibold text-text-primary">{r.pts}</td>
                      <td className="num px-2 py-2 text-right font-mono font-bold text-accent">{r.xpts.toFixed(1)}</td>
                      <td
                        className={`num px-3 py-2 text-right font-mono font-bold ${
                          r.luck_delta >= 3
                            ? "text-rose-600"
                            : r.luck_delta <= -3
                              ? "text-emerald-600"
                              : "text-text-secondary"
                        }`}
                      >
                        {r.luck_delta > 0 ? `+${r.luck_delta.toFixed(1)}` : r.luck_delta.toFixed(1)}
                      </td>
                      <td className="px-3 py-2">
                        <span
                          className={`rounded px-2 py-0.5 font-mono text-[10px] font-semibold ${
                            r.verdict === "Overperforming"
                              ? "bg-rose-500/10 text-rose-600"
                              : r.verdict === "Unlucky"
                                ? "bg-emerald-500/10 text-emerald-600"
                                : "bg-canvas text-text-muted"
                          }`}
                        >
                          {r.verdict}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {tab === "sos" && (
        <div className="overflow-hidden rounded-xl border border-border-subtle bg-surface">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle px-4 py-3">
            <div>
              <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-text-primary">
                Remaining Schedule Strength (Elo SOS) &amp; Projected Final Points
              </h2>
              <p className="text-[11px] text-text-muted">
                Measures average Elo rating of each club&apos;s unplayed home/away opponents for the rest of 2026/27.
              </p>
            </div>
            <select
              value={league}
              onChange={(e) => setLeague(e.target.value)}
              className="rounded-lg border border-border-strong bg-canvas px-3 py-1.5 font-mono text-xs text-text-primary"
            >
              {(data?.league_list ?? []).map((l) => (
                <option key={l.code} value={l.code}>
                  {l.name} ({l.country})
                </option>
              ))}
            </select>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-border-subtle bg-canvas font-mono text-[10px] uppercase text-text-muted">
                  <th className="px-3 py-2">#</th>
                  <th className="px-3 py-2">Club</th>
                  <th className="px-2 py-2 text-right">Pts</th>
                  <th className="px-2 py-2 text-right">Rem</th>
                  <th className="px-2 py-2 text-right">Opp Avg Elo</th>
                  <th className="px-2 py-2 text-center">Difficulty</th>
                  <th className="px-2 py-2 text-right">Exp PPG</th>
                  <th className="px-2 py-2 text-right">Proj Final</th>
                  <th className="px-3 py-2">Toughest Remaining Clashes</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle">
                {sosRows.map((r) => (
                  <tr key={r.team} className="hover:bg-canvas/60">
                    <td className="num px-3 py-2 font-mono text-text-muted">{r.rank}</td>
                    <td className="px-3 py-2 font-semibold text-text-primary">
                      <span className="inline-flex items-center gap-2">
                        <Crest name={r.team} />
                        <span>{r.team}</span>
                      </span>
                    </td>
                    <td className="num px-2 py-2 text-right font-mono font-semibold text-text-primary">{r.pts}</td>
                    <td className="num px-2 py-2 text-right font-mono text-text-muted">{r.remaining}</td>
                    <td className="num px-2 py-2 text-right font-mono font-bold text-text-primary">
                      {r.avg_opp_elo.toFixed(1)}
                    </td>
                    <td className="px-2 py-2 text-center">
                      <span
                        className={`rounded px-2 py-0.5 font-mono text-[10px] font-semibold ${
                          r.tier === "Brutal"
                            ? "bg-rose-500/15 text-rose-600"
                            : r.tier === "Tough"
                              ? "bg-amber-500/15 text-amber-700"
                              : r.tier === "Favourable"
                                ? "bg-emerald-500/15 text-emerald-700"
                                : "bg-canvas text-text-secondary"
                        }`}
                      >
                        {r.tier}
                      </span>
                    </td>
                    <td className="num px-2 py-2 text-right font-mono text-text-secondary">
                      {r.expected_rem_ppg.toFixed(2)}
                    </td>
                    <td className="num px-2 py-2 text-right font-mono font-bold text-accent">
                      {r.projected_final_pts.toFixed(1)}
                    </td>
                    <td className="px-3 py-2">
                      <div className="flex flex-wrap gap-1">
                        {r.toughest_5.slice(0, 3).map((t, i) => (
                          <span
                            key={`${r.team}-${t.opp}-${i}`}
                            className="rounded border border-border-subtle bg-canvas px-1.5 py-0.5 font-mono text-[10px] text-text-secondary"
                          >
                            {t.opp} ({t.venue})
                          </span>
                        ))}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "knockout" && (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-border-subtle bg-surface p-4">
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => setBracketMode("ucl")}
                className={`rounded-lg border px-3 py-1.5 font-mono text-xs font-semibold ${
                  bracketMode === "ucl"
                    ? "border-text-primary bg-text-primary text-text-inverse"
                    : "border-border-subtle bg-canvas text-text-secondary"
                }`}
              >
                UEFA Champions League 2026/27 (Top 16)
              </button>
              <button
                type="button"
                onClick={() => setBracketMode("wc")}
                className={`rounded-lg border px-3 py-1.5 font-mono text-xs font-semibold ${
                  bracketMode === "wc"
                    ? "border-text-primary bg-text-primary text-text-inverse"
                    : "border-border-subtle bg-canvas text-text-secondary"
                }`}
              >
                FIFA World Cup Knockout (Top 16 Elo)
              </button>
            </div>
            <div className="flex items-center gap-3">
              <label className="font-mono text-xs text-text-secondary">
                Upset Variance: <span className="font-bold text-text-primary">{Math.round(upsetChaos * 100)}%</span>
              </label>
              <input
                type="range"
                min={0}
                max={1}
                step={0.1}
                value={upsetChaos}
                onChange={(e) => setUpsetChaos(parseFloat(e.target.value))}
                className="w-32 accent-teal-600"
              />
            </div>
          </div>

          <div className="overflow-hidden rounded-xl border border-border-subtle bg-surface">
            <div className="flex items-center justify-between border-b border-border-subtle px-4 py-3">
              <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-text-primary">
                10,000-Run Monte Carlo Knockout Probabilities ({bracketMode === "ucl" ? "UCL 2026/27" : "FIFA World Cup"})
              </h2>
              <span className="font-mono text-[10px] text-accent">Instant Elo Engine &middot; 10,000 Runs</span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-border-subtle bg-canvas font-mono text-[10px] uppercase text-text-muted">
                    <th className="px-3 py-2">Seed</th>
                    <th className="px-3 py-2">{bracketMode === "ucl" ? "Club" : "National Team"}</th>
                    <th className="px-3 py-2 text-right">PitchAtlas Elo</th>
                    <th className="px-3 py-2 text-right">Quarter-Final %</th>
                    <th className="px-3 py-2 text-right">Semi-Final %</th>
                    <th className="px-3 py-2 text-right">Reach Final %</th>
                    <th className="px-4 py-2 text-right">Win Trophy %</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border-subtle">
                  {knockoutResults.map((row) => (
                    <tr key={row.name} className="hover:bg-canvas/60">
                      <td className="num px-3 py-2 font-mono text-text-muted">#{row.seed}</td>
                      <td className="px-3 py-2 font-semibold text-text-primary">
                        <span className="inline-flex items-center gap-2">
                          {bracketMode === "ucl" && <Crest name={row.name} />}
                          <span>{row.name}</span>
                        </span>
                      </td>
                      <td className="num px-3 py-2 text-right font-mono text-text-secondary">{row.elo.toFixed(1)}</td>
                      <td className="num px-3 py-2 text-right font-mono text-text-secondary">{row.qf.toFixed(1)}%</td>
                      <td className="num px-3 py-2 text-right font-mono text-text-secondary">{row.sf.toFixed(1)}%</td>
                      <td className="num px-3 py-2 text-right font-mono text-text-primary">{row.final.toFixed(1)}%</td>
                      <td className="num px-4 py-2 text-right">
                        <div className="inline-flex items-center gap-2">
                          <div className="h-2 w-20 overflow-hidden rounded-full bg-canvas">
                            <div
                              className="h-full rounded-full bg-teal-600"
                              style={{ width: `${Math.min(100, row.champ * 2.5)}%` }}
                            />
                          </div>
                          <span className="w-12 font-mono font-bold text-text-primary">{row.champ.toFixed(1)}%</span>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {tab === "scouting" && playerA && playerB && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <div className="space-y-4 rounded-xl border border-border-subtle bg-surface p-5 lg:col-span-7">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="font-mono text-[10px] font-semibold uppercase text-teal-600">
                  Player A (Teal Profile)
                </label>
                <select
                  value={playerA.name}
                  onChange={(e) => setPlayerAName(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-border-strong bg-canvas px-3 py-2 text-xs font-semibold text-text-primary"
                >
                  {players.map((p) => (
                    <option key={p.name} value={p.name}>
                      {p.name} ({p.club} &middot; {p.pos})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="font-mono text-[10px] font-semibold uppercase text-rose-600">
                  Player B (Rose Comparison)
                </label>
                <select
                  value={playerB.name}
                  onChange={(e) => setPlayerBName(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-border-strong bg-canvas px-3 py-2 text-xs font-semibold text-text-primary"
                >
                  {players.map((p) => (
                    <option key={p.name} value={p.name}>
                      {p.name} ({p.club} &middot; {p.pos})
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <DualRadarSvg pA={playerA} pB={playerB} />

            <div className="grid grid-cols-2 gap-3 border-t border-border-subtle pt-3 text-xs">
              <div className="rounded-lg border border-teal-600/30 bg-teal-500/5 p-3">
                <div className="flex items-center gap-2 font-bold text-text-primary">
                  <Crest name={playerA.club} />
                  <span>{playerA.name}</span>
                </div>
                <div className="mt-1 text-[11px] text-text-secondary">
                  {playerA.club} &middot; {playerA.league} &middot; {playerA.pos} ({playerA.nation})
                </div>
                {playerA.live_2026_27_goals && (
                  <div className="mt-1 font-mono text-[11px] font-semibold text-teal-700">
                    2026/27 Live Goals: {playerA.live_2026_27_goals}
                  </div>
                )}
              </div>
              <div className="rounded-lg border border-rose-600/30 bg-rose-500/5 p-3">
                <div className="flex items-center gap-2 font-bold text-text-primary">
                  <Crest name={playerB.club} />
                  <span>{playerB.name}</span>
                </div>
                <div className="mt-1 text-[11px] text-text-secondary">
                  {playerB.club} &middot; {playerB.league} &middot; {playerB.pos} ({playerB.nation})
                </div>
                {playerB.live_2026_27_goals && (
                  <div className="mt-1 font-mono text-[11px] font-semibold text-rose-700">
                    2026/27 Live Goals: {playerB.live_2026_27_goals}
                  </div>
                )}
              </div>
            </div>
          </div>

          <div className="space-y-4 lg:col-span-5">
            <div className="rounded-xl border border-border-subtle bg-surface p-5">
              <div className="font-mono text-[10px] uppercase tracking-wider text-accent">
                Head-to-Head Cosine Similarity
              </div>
              <div className="num mt-1 text-3xl font-bold text-text-primary">
                {cosineSim(playerA.axes, playerB.axes).toFixed(1)}%
              </div>
              <p className="mt-1 text-xs text-text-secondary">
                Tactical vector similarity between <span className="font-semibold">{playerA.name}</span> and{" "}
                <span className="font-semibold">{playerB.name}</span> across all 6 percentile dimensions.
              </p>

              <div className="mt-4 space-y-2">
                {AXES_DEF.map((ax) => (
                  <div key={ax.key} className="space-y-1 text-xs">
                    <div className="flex justify-between font-mono text-[11px]">
                      <span className="text-text-secondary">{ax.label}</span>
                      <span>
                        <span className="font-bold text-teal-600">{playerA.axes[ax.key]}</span>
                        <span className="mx-1 text-text-muted">vs</span>
                        <span className="font-bold text-rose-600">{playerB.axes[ax.key]}</span>
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="rounded-xl border border-border-subtle bg-surface p-5">
              <h3 className="font-mono text-xs font-semibold uppercase tracking-wider text-text-primary">
                Top 5 Closest Tactical Matches to {playerA.name}
              </h3>
              <div className="mt-3 divide-y divide-border-subtle">
                {similarToA.map(({ player, similarity }) => (
                  <button
                    key={player.name}
                    type="button"
                    onClick={() => setPlayerBName(player.name)}
                    className="flex w-full items-center justify-between py-2 text-left text-xs transition-colors hover:bg-canvas/60"
                  >
                    <span className="inline-flex items-center gap-2">
                      <Crest name={player.club} />
                      <span>
                        <span className="font-semibold text-text-primary">{player.name}</span>
                        <span className="ml-1.5 text-[11px] text-text-muted">({player.club})</span>
                      </span>
                    </span>
                    <span className="num rounded bg-accent/15 px-2 py-0.5 font-mono text-[11px] font-bold text-accent">
                      {similarity.toFixed(1)}%
                    </span>
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}
    </main>
  );
}
