"use client";

import { useMemo } from "react";
import type * as echarts from "echarts";
import ChartCard from "@/components/ChartCard";
import { useChartTheme } from "@/lib/chartTheme";
import {
  asNum,
  asRecord,
  downloadCsv,
  downloadJson,
  fmtDate,
  fmtInt,
  fmtNum,
  fmtPct,
} from "@/lib/format";
import { fmtObjectiveLabel, type AtStakeFixture } from "@/components/LiveSimulationDesk";

export interface ProjectedClubRow {
  team: string;
  current_points: number | null;
  played: number | null;
  expected_points: number;
  title_prob: number;
  top_k_prob: number | null;
  relegation_prob: number | null;
  expected_rank: number | null;
}

function normProb(v: number | null): number | null {
  if (v == null || !Number.isFinite(v)) return null;
  return v > 1.001 ? v / 100 : v;
}

const EXPORT_BTN =
  "rounded-md border border-border-strong bg-surface px-2 py-1 font-mono text-[10px] font-semibold uppercase tracking-wide text-text-secondary transition-colors hover:border-accent-emerald hover:text-accent-emerald";

export default function LeagueTwinDesk({
  leagueCode,
  table,
  atStake,
}: {
  leagueCode: string;
  table: ProjectedClubRow[];
  atStake: AtStakeFixture[];
}) {
  const chartTheme = useChartTheme();
  const sorted = useMemo(
    () => [...table].sort((a, b) => b.expected_points - a.expected_points),
    [table]
  );

  const pointsOption = useMemo<echarts.EChartsCoreOption>(() => {
    const minPts = sorted.reduce((m, r) => Math.min(m, r.expected_points), 100);
    const maxPts = sorted.reduce((m, r) => Math.max(m, r.expected_points), 0);

    return {
      grid: { top: 18, right: 48, bottom: 34, left: 148 },
      tooltip: {
        ...chartTheme.tooltip,
        trigger: "axis",
        axisPointer: { type: "shadow" },
        formatter: (params: unknown) => {
          const arr = Array.isArray(params) ? params : [];
          const first = asRecord(arr[0]);
          const idx = asNum(first?.dataIndex);
          if (idx == null || !sorted[idx]) return "";
          const r = sorted[idx];
          return `<div style="line-height:1.6">
            <div style="font-weight:700;color:${chartTheme.text}">${idx + 1}. ${r.team}</div>
            <div>Expected Pts: <strong>${fmtNum(r.expected_points, 1)}</strong></div>
            <div>Title Prob: <strong>${fmtPct(r.title_prob)}</strong></div>
            ${r.top_k_prob != null ? `<div>Top-K Prob: <strong>${fmtPct(r.top_k_prob)}</strong></div>` : ""}
            ${r.relegation_prob != null ? `<div>Relegation Prob: <strong>${fmtPct(r.relegation_prob)}</strong></div>` : ""}
          </div>`;
        },
      },
      xAxis: {
        type: "value",
        min: Math.max(0, Math.floor(minPts - 6)),
        max: Math.ceil(maxPts + 5),
        name: "Expected Final Points",
        nameLocation: "middle",
        nameGap: 22,
        nameTextStyle: chartTheme.axisLabel,
        axisLabel: chartTheme.axisLabel,
        splitLine: chartTheme.splitLine,
      },
      yAxis: {
        type: "category",
        inverse: true,
        data: sorted.map((r, i) => `${i + 1}. ${r.team}`),
        axisLabel: { ...chartTheme.axisLabel, fontSize: 10 },
      },
      series: [
        {
          type: "bar",
          barWidth: 12,
          data: sorted.map((r) => ({
            value: Number(r.expected_points.toFixed(1)),
            itemStyle: {
              color:
                r.title_prob >= 0.15
                  ? chartTheme.colors.emerald
                  : (r.relegation_prob ?? 0) >= 0.25
                    ? chartTheme.colors.crimson
                    : chartTheme.muted,
            },
          })),
          label: {
            show: true,
            position: "right",
            formatter: "{c}",
            color: chartTheme.text,
            fontFamily: chartTheme.fontMono,
            fontSize: 10,
          },
        },
      ],
    };
  }, [sorted, chartTheme]);

  const sortedStake = useMemo(
    () => [...atStake].sort((a, b) => b.leverage - a.leverage),
    [atStake]
  );

  return (
    <div className="space-y-8">
      <div className="grid gap-6 lg:grid-cols-[1.25fr_0.75fr]">
        <section className="studio-card overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle px-4 py-3">
            <div>
              <h2 className="text-sm font-bold text-text-primary">
                Projected Final Standings ({leagueCode})
              </h2>
              <p className="text-xs text-text-muted">
                Mean points and finish probabilities across 10,000 simulated season completions.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() =>
                  downloadCsv(
                    `pitchatlas-live-${leagueCode}`,
                    sorted.map((r, i) => ({ rank: i + 1, ...r }))
                  )
                }
                title={`Download ${leagueCode} projected standings as CSV`}
                className={EXPORT_BTN}
              >
                CSV
              </button>
              <button
                type="button"
                onClick={() => downloadJson(`pitchatlas-live-${leagueCode}`, sorted)}
                title={`Download ${leagueCode} projected standings as JSON`}
                className={EXPORT_BTN}
              >
                JSON
              </button>
            </div>
          </div>

          <div className="custom-scrollbar overflow-x-auto">
            <table className="studio-table min-w-[680px]">
              <thead>
                <tr>
                  <th className="w-10 text-left">#</th>
                  <th className="sticky-col text-left">Club</th>
                  <th className="text-right">Cur Pts</th>
                  <th className="text-right">xPts</th>
                  <th className="min-w-[130px] text-right">Title %</th>
                  <th className="text-right">Top-K %</th>
                  <th className="text-right">Relegation %</th>
                </tr>
              </thead>
              <tbody>
                {sorted.map((r, idx) => (
                  <tr key={r.team}>
                    <td className="num text-xs text-text-muted">{idx + 1}</td>
                    <td className="sticky-col font-semibold text-text-primary">{r.team}</td>
                    <td className="num text-right text-xs text-text-muted">
                      {r.current_points != null ? fmtInt(r.current_points) : "-"}
                    </td>
                    <td className="num text-right font-bold text-text-primary">
                      {fmtNum(r.expected_points, 1)}
                    </td>
                    <td>
                      <div className="flex items-center justify-end gap-2">
                        <div className="h-1.5 w-16 overflow-hidden rounded-full bg-subtle">
                          <div
                            className="h-full bg-accent-emerald"
                            style={{ width: `${Math.min(100, r.title_prob * 100)}%` }}
                          />
                        </div>
                        <span
                          className={`num w-12 text-right font-semibold ${
                            r.title_prob >= 0.05 ? "text-accent-emerald" : "text-text-muted"
                          }`}
                        >
                          {fmtPct(r.title_prob)}
                        </span>
                      </div>
                    </td>
                    <td className="num text-right text-accent-sky">
                      {r.top_k_prob != null ? fmtPct(r.top_k_prob) : "-"}
                    </td>
                    <td
                      className={`num text-right ${
                        (r.relegation_prob ?? 0) >= 0.15
                          ? "font-semibold text-accent-rose"
                          : "text-text-muted"
                      }`}
                    >
                      {r.relegation_prob != null ? fmtPct(r.relegation_prob) : "-"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <ChartCard
          title="Expected Points Ladder"
          subtitle="Emerald: title contenders (>=15%). Crimson: relegation risk (>=25%)."
          option={pointsOption}
          height={Math.max(380, sorted.length * 26 + 70)}
          exportName={`pitchatlas-xpts-${leagueCode}`}
        />
      </div>

      {sortedStake.length > 0 && (
        <section className="studio-card overflow-hidden">
          <div className="border-b border-border-subtle px-4 py-3">
            <h2 className="text-sm font-bold text-text-primary">
              {leagueCode} High-Leverage Fixtures ({sortedStake.length})
            </h2>
            <p className="text-xs text-text-muted">
              All probabilities standardized to percentages. Swing reflects Win minus Loss impact in percentage points.
            </p>
          </div>

          <div className="custom-scrollbar overflow-x-auto">
            <table className="studio-table min-w-[900px]">
              <thead>
                <tr>
                  <th className="text-left">Date</th>
                  <th className="text-left">Fixture</th>
                  <th className="text-left">Focus Club</th>
                  <th className="text-left">Objective</th>
                  <th className="text-right">If Win</th>
                  <th className="text-right">If Draw</th>
                  <th className="text-right">If Loss</th>
                  <th className="min-w-[140px] text-right">Swing (pp)</th>
                </tr>
              </thead>
              <tbody>
                {sortedStake.map((m, idx) => {
                  const pW = normProb(m.prob_if_win);
                  const pD = normProb(m.prob_if_draw);
                  const pL = normProb(m.prob_if_loss);
                  const swingPp = (normProb(m.leverage) ?? 0) * 100;
                  return (
                    <tr key={`${m.home_team}-${m.away_team}-${m.objective}-${idx}`}>
                      <td className="num text-xs text-text-muted">
                        {m.date ? fmtDate(m.date) : "-"}
                      </td>
                      <td className="text-xs text-text-primary">
                        <span className="font-medium">{m.home_team}</span>{" "}
                        <span className="text-text-muted">vs</span>{" "}
                        <span className="font-medium">{m.away_team}</span>
                      </td>
                      <td className="font-semibold text-text-primary">{m.focus_team}</td>
                      <td>
                        <span className="inline-block rounded border border-border-subtle bg-subtle px-1.5 py-0.5 font-mono text-[10px] font-semibold text-text-secondary">
                          {fmtObjectiveLabel(m.objective)}
                        </span>
                      </td>
                      <td className="num text-right text-accent-emerald">
                        {pW != null ? fmtPct(pW) : "-"}
                      </td>
                      <td className="num text-right text-text-secondary">
                        {pD != null ? fmtPct(pD) : "-"}
                      </td>
                      <td className="num text-right text-accent-rose">
                        {pL != null ? fmtPct(pL) : "-"}
                      </td>
                      <td>
                        <div className="flex items-center justify-end gap-2">
                          <div className="h-1.5 w-16 overflow-hidden rounded-full bg-subtle">
                            <div
                              className="h-full bg-accent-emerald"
                              style={{ width: `${Math.min(100, swingPp)}%` }}
                            />
                          </div>
                          <span className="num w-14 text-right font-bold text-text-primary">
                            +{fmtNum(swingPp, 1)}pp
                          </span>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
