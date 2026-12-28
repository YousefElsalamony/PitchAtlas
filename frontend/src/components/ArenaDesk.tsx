"use client";

import { useMemo, useState } from "react";
import type * as echarts from "echarts";
import ChartCard from "@/components/ChartCard";
import { useChartTheme } from "@/lib/chartTheme";
import {
  asNum,
  asRecord,
  downloadCsv,
  downloadJson,
  fmtInt,
  fmtModelName,
  fmtNum,
  fmtPct,
  fmtPVal,
  fmtSigned,
} from "@/lib/format";

export interface ArenaBoardRow {
  model: string;
  variant: string;
  rps: number;
  logloss: number | null;
  brier: number | null;
  ece: number | null;
  accuracy: number | null;
  n_matches: number | null;
}

export interface DmRow {
  model_a: string;
  model_b: string;
  dm_stat: number;
  p_value: number | null;
  p_fdr: number | null;
  significant: boolean;
}

export interface ConformalRow {
  model: string;
  alpha: number | null;
  target_coverage: number | null;
  empirical_coverage: number | null;
  avg_set_size: number | null;
  singleton_rate: number | null;
}

export interface GoalMetricRow {
  model: string;
  n: number | null;
  poisson_deviance: number | null;
  mae_home_goals: number | null;
  mae_away_goals: number | null;
  mae_goals: number | null;
  mean_lambda_home: number | null;
  mean_lambda_away: number | null;
}

export interface ShapFeatureRow {
  feature: string;
  importance: number;
  direction: number | null;
}

type MetricKey = "rps" | "logloss" | "brier" | "ece";

const FEATURE_LABELS: Record<string, string> = {
  elo_diff_prior: "Pre-Match Elo Differential",
  golo_net_diff: "Golo Net Strength Differential",
  golo_att_diff: "Golo Attack Differential",
  golo_def_diff: "Golo Defense Differential",
  glicko_diff_prior: "Glicko-2 Rating Differential",
  pi_diff_prior: "Pi-Rating Differential",
  dc_home_prob: "Dixon-Coles Home Win Probability",
  dc_away_prob: "Dixon-Coles Away Win Probability",
  dc_draw_prob: "Dixon-Coles Draw Probability",
  dc_exp_goal_diff: "Dixon-Coles Expected Goal Diff",
  hfa_elo_league: "League Home-Field Elo Prior",
  hfa_goals_league: "League Home-Field Goals Prior",
  home_form_ppg_5: "Home 5-Match PPG Form",
  away_form_ppg_5: "Away 5-Match PPG Form",
  home_form_gd_10: "Home 10-Match Goal Diff",
  away_form_gd_10: "Away 10-Match Goal Diff",
  rest_days_diff: "Rest Days Advantage",
};

function fmtFeatureLabel(raw: string): string {
  if (FEATURE_LABELS[raw]) return FEATURE_LABELS[raw];
  return raw
    .replace(/_/g, " ")
    .replace(/\bdiff\b/gi, "Diff")
    .replace(/\belo\b/gi, "Elo")
    .replace(/\bgolo\b/gi, "Golo")
    .replace(/\bhfa\b/gi, "HFA")
    .replace(/\bdc\b/gi, "Dixon-Coles")
    .replace(/\bppg\b/gi, "PPG")
    .replace(/\bgd\b/gi, "GD")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

function fmtVariantLabel(v: string): string {
  const lower = v.toLowerCase();
  if (lower === "calibrated" || lower === "cal") return "Calibrated";
  if (lower === "raw") return "Raw";
  if (lower === "dirichlet") return "Dirichlet";
  if (lower === "isotonic") return "Isotonic";
  if (lower === "temperature" || lower === "temp") return "Temp Scaled";
  return v.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

const EXPORT_BTN =
  "rounded-md border border-border-strong bg-surface px-2.5 py-1 font-mono text-[10px] font-semibold uppercase tracking-wide text-text-secondary transition-colors hover:border-accent-emerald hover:text-accent-emerald";

export default function ArenaDesk({
  leaderboard,
  dmRows,
  conformalRows,
  shapRows,
  goalMetrics = [],
}: {
  leaderboard: ArenaBoardRow[];
  dmRows: DmRow[];
  conformalRows: ConformalRow[];
  shapRows: ShapFeatureRow[];
  goalMetrics?: GoalMetricRow[];
}) {
  const variants = useMemo(() => {
    const set = new Set<string>();
    for (const r of leaderboard) set.add(r.variant);
    return Array.from(set);
  }, [leaderboard]);

  const [selectedVariant, setSelectedVariant] = useState<string>(
    () =>
      variants.find((v) => v.toLowerCase().includes("cal")) ??
      variants[0] ??
      "calibrated"
  );
  const [metric, setMetric] = useState<MetricKey>("rps");
  const chartTheme = useChartTheme();

  const activeRows = useMemo(() => {
    const filtered =
      variants.length > 1
        ? leaderboard.filter((r) => r.variant === selectedVariant)
        : leaderboard;
    return [...filtered].sort((a, b) => {
      const av = a[metric] ?? Infinity;
      const bv = b[metric] ?? Infinity;
      return av - bv;
    });
  }, [leaderboard, variants.length, selectedVariant, metric]);

  const climRow = useMemo(
    () => activeRows.find((r) => r.model === "climatology") ?? null,
    [activeRows]
  );

  const metricChartOption = useMemo<echarts.EChartsCoreOption>(() => {
    const valid = activeRows.filter((r) => r[metric] != null);
    const vals = valid.map((r) => Number(r[metric]));
    const minVal = vals.length > 0 ? Math.min(...vals) : 0;
    const maxVal = vals.length > 0 ? Math.max(...vals) : 1;
    const span = Math.max(maxVal - minVal, 0.002);
    const xMin = Math.max(0, Number((minVal - span * 0.28).toFixed(4)));
    const xMax = Number((maxVal + span * 0.22).toFixed(4));

    const labelMap: Record<MetricKey, string> = {
      rps: "Ranked Probability Score (lower is better)",
      logloss: "Multi-Class Log Loss (lower is better)",
      brier: "Multi-Class Brier Score (lower is better)",
      ece: "Expected Calibration Error (lower is better)",
    };

    return {
      grid: { top: 20, right: 64, bottom: 42, left: 118 },
      tooltip: {
        ...chartTheme.tooltip,
        trigger: "axis",
        axisPointer: { type: "shadow" },
        formatter: (params: unknown) => {
          const arr = Array.isArray(params) ? params : [];
          const first = asRecord(arr[0]);
          const idx = asNum(first?.dataIndex);
          if (idx == null || !valid[idx]) return "";
          const row = valid[idx];
          const delta =
            climRow && climRow[metric] != null && row[metric] != null
              ? Number(row[metric]) - Number(climRow[metric])
              : null;
          return `<div style="line-height:1.6">
            <div style="font-weight:700;color:${chartTheme.text}">${fmtModelName(row.model)}</div>
            <div>${metric.toUpperCase()}: <strong>${fmtNum(row[metric], 5)}</strong></div>
            ${
              delta != null && row.model !== "climatology"
                ? `<div>vs Climatology: <strong>${fmtSigned(delta, 5)}</strong></div>`
                : ""
            }
            <div>LogLoss: ${fmtNum(row.logloss, 5)} &middot; ECE: ${fmtNum(row.ece, 5)}</div>
          </div>`;
        },
      },
      xAxis: {
        type: "value",
        min: xMin,
        max: xMax,
        name: labelMap[metric],
        nameLocation: "middle",
        nameGap: 26,
        nameTextStyle: chartTheme.axisLabel,
        axisLabel: {
          ...chartTheme.axisLabel,
          formatter: (v: number) => v.toFixed(metric === "ece" ? 3 : 4),
        },
        splitLine: chartTheme.splitLine,
      },
      yAxis: {
        type: "category",
        inverse: true,
        data: valid.map((r) => fmtModelName(r.model)),
        axisLabel: chartTheme.axisLabel,
      },
      series: [
        {
          type: "bar",
          barWidth: 4,
          data: valid.map((r, i) => ({
            value: Number(r[metric]),
            itemStyle: {
              color:
                i === 0
                  ? chartTheme.colors.emerald
                  : r.model === "climatology"
                    ? chartTheme.muted
                    : chartTheme.colors.indigo,
            },
          })),
        },
        {
          type: "scatter",
          symbolSize: 11,
          z: 5,
          data: valid.map((r, i) => ({
            value: Number(r[metric]),
            itemStyle: {
              color:
                i === 0
                  ? chartTheme.colors.emerald
                  : r.model === "climatology"
                    ? chartTheme.muted
                    : chartTheme.colors.indigo,
              borderColor: chartTheme.surface,
              borderWidth: 1.5,
            },
          })),
          label: {
            show: true,
            position: "right",
            distance: 8,
            formatter: (p: unknown) => {
              const rec = asRecord(p);
              const val = asNum(rec?.value);
              return val != null ? val.toFixed(5) : "";
            },
            color: chartTheme.text,
            fontFamily: chartTheme.fontMono,
            fontSize: 11,
          },
        },
      ],
    };
  }, [activeRows, metric, climRow, chartTheme]);

  const dmOption = useMemo<echarts.EChartsCoreOption | null>(() => {
    if (dmRows.length === 0) return null;
    const orderedModels = activeRows.map((r) => r.model);
    const modelSet = new Set(orderedModels);
    for (const r of dmRows) {
      modelSet.add(r.model_a);
      modelSet.add(r.model_b);
    }
    const models = Array.from(modelSet);

    const lookup = new Map<string, DmRow>();
    for (const r of dmRows) {
      lookup.set(`${r.model_a}|${r.model_b}`, r);
      if (!lookup.has(`${r.model_b}|${r.model_a}`)) {
        lookup.set(`${r.model_b}|${r.model_a}`, {
          ...r,
          model_a: r.model_b,
          model_b: r.model_a,
          dm_stat: -r.dm_stat,
        });
      }
    }

    const cells: Array<[number, number, number | string]> = [];
    let maxAbs = 5;
    for (let i = 0; i < models.length; i++) {
      for (let j = 0; j < models.length; j++) {
        if (i === j) {
          cells.push([j, i, "-"]);
          continue;
        }
        const pair = lookup.get(`${models[i]}|${models[j]}`);
        if (pair) {
          maxAbs = Math.max(maxAbs, Math.min(50, Math.abs(pair.dm_stat)));
          cells.push([j, i, Number(pair.dm_stat.toFixed(2))]);
        } else {
          cells.push([j, i, "-"]);
        }
      }
    }

    const displayModels = models.map((m) => fmtModelName(m));

    return {
      grid: { top: 20, right: 20, bottom: 72, left: 108 },
      tooltip: {
        ...chartTheme.tooltip,
        position: "top",
        formatter: (params: unknown) => {
          const rec = asRecord(params);
          const val = Array.isArray(rec?.value) ? rec.value : [];
          const col = asNum(val[0]);
          const row = asNum(val[1]);
          if (col == null || row == null || col === row) return "";
          const ma = models[row];
          const mb = models[col];
          const pair = lookup.get(`${ma}|${mb}`);
          if (!pair) return "";
          return `<div style="line-height:1.6">
            <div style="font-weight:700;color:${chartTheme.text}">${fmtModelName(ma)} vs ${fmtModelName(mb)}</div>
            <div>DM Stat: <strong>${fmtSigned(pair.dm_stat, 2)}</strong></div>
            <div>FDR p-value: <strong>${fmtPVal(pair.p_fdr ?? pair.p_value)}</strong></div>
            <div>${pair.significant ? "Significant at FDR < 0.05" : "Not significant at FDR 0.05"}</div>
          </div>`;
        },
      },
      xAxis: {
        type: "category",
        data: displayModels,
        axisLabel: { ...chartTheme.axisLabel, rotate: 24, fontSize: 10 },
        splitArea: { show: true, areaStyle: { color: [chartTheme.surface, chartTheme.canvas] } },
      },
      yAxis: {
        type: "category",
        inverse: true,
        data: displayModels,
        axisLabel: { ...chartTheme.axisLabel, fontSize: 10 },
        splitArea: { show: true, areaStyle: { color: [chartTheme.surface, chartTheme.canvas] } },
      },
      visualMap: {
        min: -maxAbs,
        max: maxAbs,
        show: false,
        inRange: {
          color: [
            chartTheme.colors.crimson,
            chartTheme.colors.roseSoft,
            chartTheme.border,
            chartTheme.colors.emeraldSoft,
            chartTheme.colors.emerald,
          ],
        },
      },
      series: [
        {
          type: "heatmap",
          data: cells,
          label: {
            show: true,
            fontFamily: chartTheme.fontMono,
            fontSize: 10,
            color: chartTheme.text,
            formatter: (p: unknown) => {
              const rec = asRecord(p);
              const val = Array.isArray(rec?.value) ? rec.value : [];
              const v = val[2];
              if (typeof v !== "number") return "";
              const col = asNum(val[0]);
              const row = asNum(val[1]);
              const pair =
                col != null && row != null
                  ? lookup.get(`${models[row]}|${models[col]}`)
                  : null;
              return `${v > 0 ? "+" : ""}${v.toFixed(1)}${pair?.significant ? "*" : ""}`;
            },
          },
        },
      ],
    };
  }, [dmRows, activeRows, chartTheme]);

  const shapOption = useMemo<echarts.EChartsCoreOption | null>(() => {
    if (shapRows.length === 0) return null;
    const top = [...shapRows]
      .sort((a, b) => Math.abs(b.importance) - Math.abs(a.importance))
      .slice(0, 15);

    return {
      grid: { top: 18, right: 48, bottom: 36, left: 196 },
      tooltip: {
        ...chartTheme.tooltip,
        trigger: "axis",
        axisPointer: { type: "shadow" },
      },
      xAxis: {
        type: "value",
        name: "Mean |SHAP| Impact",
        nameLocation: "middle",
        nameGap: 24,
        nameTextStyle: chartTheme.axisLabel,
        axisLabel: chartTheme.axisLabel,
        splitLine: chartTheme.splitLine,
      },
      yAxis: {
        type: "category",
        inverse: true,
        data: top.map((r) => fmtFeatureLabel(r.feature)),
        axisLabel: { ...chartTheme.axisLabel, fontSize: 10 },
      },
      series: [
        {
          type: "bar",
          barWidth: 12,
          data: top.map((r, i) => ({
            value: Number(Math.abs(r.importance).toFixed(5)),
            itemStyle: {
              color: i < 3 ? chartTheme.colors.emerald : chartTheme.muted,
            },
          })),
        },
      ],
    };
  }, [shapRows, chartTheme]);

  return (
    <div className="space-y-8">
      <section className="studio-card">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle px-4 py-3">
          <div>
            <h2 className="text-sm font-bold text-text-primary">
              Out-of-Sample Model Leaderboard
            </h2>
            <p className="text-xs text-text-muted">
              Ranked by {metric.toUpperCase()} (lower is better). Deltas measured relative to Climatology baseline.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {variants.length > 1 && (
              <div className="flex rounded-md border border-border-strong bg-surface p-0.5 font-mono text-[10px]">
                {variants.map((v) => (
                  <button
                    key={v}
                    type="button"
                    aria-pressed={selectedVariant === v}
                    onClick={() => setSelectedVariant(v)}
                    className={`rounded px-2.5 py-1 font-semibold transition-colors ${
                      selectedVariant === v
                        ? "bg-accent-emerald text-on-accent-emerald"
                        : "text-text-secondary hover:text-text-primary"
                    }`}
                  >
                    {fmtVariantLabel(v)}
                  </button>
                ))}
              </div>
            )}

            <button
              type="button"
              onClick={() =>
                downloadCsv(
                  "pitchatlas-arena-leaderboard",
                  activeRows.map((r) => ({ ...r }))
                )
              }
              className={EXPORT_BTN}
            >
              CSV
            </button>
            <button
              type="button"
              onClick={() => downloadJson("pitchatlas-arena-leaderboard", activeRows)}
              className={EXPORT_BTN}
            >
              JSON
            </button>
          </div>
        </div>

        <div className="custom-scrollbar overflow-x-auto">
          <table className="studio-table min-w-[760px]">
            <thead>
              <tr>
                <th className="w-10 text-left">#</th>
                <th className="sticky-col text-left">Model</th>
                <th className="text-right">RPS</th>
                <th className="text-right">&Delta; vs Clim</th>
                <th className="text-right">LogLoss</th>
                <th className="text-right">Brier</th>
                <th className="text-right">ECE</th>
                <th className="text-right">Accuracy</th>
              </tr>
            </thead>
            <tbody>
              {activeRows.map((r, idx) => {
                const deltaRps = climRow != null ? r.rps - climRow.rps : null;
                return (
                  <tr key={`${r.model}-${r.variant}`}>
                    <td className="num text-xs text-text-muted">{idx + 1}</td>
                    <td className="sticky-col font-semibold text-text-primary">
                      {fmtModelName(r.model)}
                      {idx === 0 && (
                        <span className="ml-2 rounded border border-accent-emerald/40 bg-accent-emerald-soft px-1.5 py-0.5 font-mono text-[9px] font-bold uppercase text-accent-emerald">
                          Leader
                        </span>
                      )}
                    </td>
                    <td className={`num text-right font-bold ${idx === 0 ? "text-accent-emerald" : "text-text-primary"}`}>
                      {fmtNum(r.rps, 5)}
                    </td>
                    <td
                      className={`num text-right text-xs ${
                        deltaRps != null && deltaRps < 0
                          ? "font-semibold text-accent-emerald"
                          : "text-text-muted"
                      }`}
                    >
                      {deltaRps != null && r.model !== "climatology"
                        ? fmtSigned(deltaRps, 5)
                        : "-"}
                    </td>
                    <td className="num text-right">{fmtNum(r.logloss, 5)}</td>
                    <td className="num text-right">{fmtNum(r.brier, 5)}</td>
                    <td className="num text-right">{fmtNum(r.ece, 5)}</td>
                    <td className="num text-right">
                      {r.accuracy != null ? fmtPct(r.accuracy) : "-"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      <div className={`grid gap-6 ${dmOption ? "lg:grid-cols-2" : ""}`}>
        <ChartCard
          title="Model Accuracy Separation (Zoomed Axis)"
          subtitle="Truncated axis highlights statistically significant margins hidden by zero-origin bar charts."
          option={metricChartOption}
          height={330}
          exportName={`pitchatlas-arena-${metric}`}
          controls={
            <div className="flex rounded-md border border-border-strong bg-surface p-0.5 font-mono text-[10px]">
              {(
                [
                  { id: "rps", label: "RPS" },
                  { id: "logloss", label: "LogLoss" },
                  { id: "brier", label: "Brier" },
                  { id: "ece", label: "ECE" },
                ] as const
              ).map((m) => (
                <button
                  key={m.id}
                  type="button"
                  aria-pressed={metric === m.id}
                  onClick={() => setMetric(m.id)}
                  className={`rounded px-2 py-1 font-semibold transition-colors ${
                    metric === m.id
                      ? "bg-accent-emerald text-on-accent-emerald"
                      : "text-text-secondary hover:text-text-primary"
                  }`}
                >
                  {m.label}
                </button>
              ))}
            </div>
          }
        />

        {dmOption && (
          <ChartCard
            title="Diebold-Mariano Pairwise Significance Matrix"
            subtitle="Test statistic on RPS differences; asterisks mark pairs significant after Benjamini-Hochberg FDR < 0.05."
            option={dmOption}
            height={330}
            exportName="pitchatlas-dm-matrix"
            footer="Positive green cells indicate row model outperforms column model."
          />
        )}
      </div>

      {goalMetrics.length > 0 && (
        <section className="studio-card">
          <div className="border-b border-border-subtle px-4 py-3">
            <h2 className="text-sm font-bold text-text-primary">
              Goal-Count Forecasting Metrics (Poisson Deviance &amp; MAE)
            </h2>
            <p className="text-xs text-text-muted">
              Out-of-sample expected goal calibration across scoreline-generating models.
            </p>
          </div>
          <div className="custom-scrollbar overflow-x-auto">
            <table className="studio-table min-w-[760px]">
              <thead>
                <tr>
                  <th className="sticky-col text-left">Model</th>
                  <th className="text-right">Matches</th>
                  <th className="text-right">Poisson Deviance</th>
                  <th className="text-right">Goal MAE</th>
                  <th className="text-right">Home MAE</th>
                  <th className="text-right">Away MAE</th>
                  <th className="text-right">Mean &lambda; (H / A)</th>
                </tr>
              </thead>
              <tbody>
                {goalMetrics.map((g) => (
                  <tr key={g.model}>
                    <td className="sticky-col font-semibold text-text-primary">{fmtModelName(g.model)}</td>
                    <td className="num text-right text-text-muted">{fmtInt(g.n)}</td>
                    <td className="num text-right font-bold text-accent-emerald">
                      {fmtNum(g.poisson_deviance, 4)}
                    </td>
                    <td className="num text-right">{fmtNum(g.mae_goals, 4)}</td>
                    <td className="num text-right">{fmtNum(g.mae_home_goals, 4)}</td>
                    <td className="num text-right">{fmtNum(g.mae_away_goals, 4)}</td>
                    <td className="num text-right text-xs text-text-secondary">
                      {fmtNum(g.mean_lambda_home, 2)} / {fmtNum(g.mean_lambda_away, 2)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {(shapOption || conformalRows.length > 0) && (
        <div className={`grid gap-6 ${shapOption && conformalRows.length > 0 ? "lg:grid-cols-[1.15fr_0.85fr]" : ""}`}>
          {shapOption && (
            <ChartCard
              title="Top Causal Pre-Match Feature Importance (SHAP)"
              subtitle="Mean absolute SHAP contribution across walk-forward evaluation folds."
              option={shapOption}
              height={390}
              exportName="pitchatlas-arena-shap"
            />
          )}

          {conformalRows.length > 0 && (
            <section className="studio-card">
              <div className="border-b border-border-subtle px-4 py-3">
                <h3 className="text-sm font-bold text-text-primary">
                  Conformal Prediction Set Calibration
                </h3>
                <p className="mt-0.5 text-xs text-text-muted">
                  Finite-sample coverage versus average prediction set size (1 = singleton outcome, 3 = all outcomes).
                </p>
              </div>
              <div className="custom-scrollbar overflow-x-auto">
                <table className="studio-table min-w-[480px]">
                  <thead>
                    <tr>
                      <th className="sticky-col text-left">Model</th>
                      <th className="text-right">Target</th>
                      <th className="text-right">Empirical</th>
                      <th className="text-right">Avg Size</th>
                      <th className="text-right">Singleton</th>
                    </tr>
                  </thead>
                  <tbody>
                    {conformalRows.map((c, idx) => {
                      const gap =
                        c.empirical_coverage != null && c.target_coverage != null
                          ? c.empirical_coverage - c.target_coverage
                          : null;
                      return (
                        <tr key={`${c.model}-${c.alpha != null ? Number(c.alpha).toFixed(4) : "na"}-${idx}`}>
                          <td className="sticky-col font-semibold text-text-primary">
                            {fmtModelName(c.model)}
                          </td>
                          <td className="num text-right text-text-muted">
                            {c.target_coverage != null
                              ? fmtPct(c.target_coverage)
                              : c.alpha != null
                                ? fmtPct(1 - c.alpha)
                                : "-"}
                          </td>
                          <td
                            className={`num text-right font-bold ${
                              gap != null && Math.abs(gap) <= 0.015
                                ? "text-accent-emerald"
                                : "text-text-primary"
                            }`}
                          >
                            {c.empirical_coverage != null ? fmtPct(c.empirical_coverage) : "-"}
                          </td>
                          <td className="num text-right">{fmtNum(c.avg_set_size, 2)}</td>
                          <td className="num text-right">
                            {c.singleton_rate != null ? fmtPct(c.singleton_rate) : "-"}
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
      )}
    </div>
  );
}
