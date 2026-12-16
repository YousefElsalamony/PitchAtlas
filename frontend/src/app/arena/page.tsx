import { apiGet } from "@/lib/api";
import type { ArenaSummaryResponse } from "@/lib/types";
import { asNum, asRecord, fmtInt, fmtModelName, fmtNum, fmtSigned } from "@/lib/format";
import { PageHero, StudioContainer } from "@/components/StudioUI";
import ArenaDesk, {
  type ArenaBoardRow,
  type ConformalRow,
  type DmRow, type GoalMetricRow,
  type ShapFeatureRow,
} from "@/components/ArenaDesk";

export const dynamic = "force-dynamic";

async function fetchFirst(paths: string[]): Promise<unknown | null> {
  for (const p of paths) {
    try {
      return await apiGet<unknown>(p);
    } catch {
      // Try next candidate path
    }
  }
  return null;
}

function asArray(val: unknown): unknown[] {
  if (Array.isArray(val)) return val;
  const rec = asRecord(val);
  if (!rec) return [];
  for (const key of ["rows", "items", "data", "results", "pairs", "features", "leaderboard"]) {
    if (Array.isArray(rec[key])) return rec[key] as unknown[];
  }
  return [];
}

function normalizeLeaderboard(raw: unknown, fallbackSummary: ArenaSummaryResponse | null): ArenaBoardRow[] {
  const list = asArray(raw);
  const parsed: ArenaBoardRow[] = [];

  for (const item of list) {
    const r = asRecord(item);
    if (!r) continue;
    const model = typeof r.model === "string" ? r.model : typeof r.name === "string" ? r.name : null;
    const rps = asNum(r.rps ?? r.rps_mean ?? r.mean_rps);
    if (!model || rps == null) continue;
    const variant =
      typeof r.variant === "string"
        ? r.variant
        : typeof r.calibration === "string"
          ? r.calibration
          : typeof r.stage === "string"
            ? r.stage
            : "calibrated";
    parsed.push({
      model,
      variant,
      rps,
      logloss: asNum(r.logloss ?? r.log_loss),
      brier: asNum(r.brier ?? r.brier_score),
      ece: asNum(r.ece),
      accuracy: asNum(r.accuracy ?? r.acc),
      n_matches: asNum(r.n_matches ?? r.n),
    });
  }

  if (parsed.length > 0) return parsed;

  return (fallbackSummary?.leaderboard ?? []).map((row) => {
    const r = asRecord(row);
    return {
      model: row.model,
      variant: "calibrated",
      rps: row.rps,
      logloss: row.logloss ?? null,
      brier: asNum(r?.brier ?? r?.brier_score),
      ece: row.ece ?? null,
      accuracy: asNum(r?.accuracy ?? r?.acc),
      n_matches: asNum(r?.n_matches),
    };
  });
}

function normalizeDm(raw: unknown): DmRow[] {
  const out: DmRow[] = [];
  for (const item of asArray(raw)) {
    const r = asRecord(item);
    if (!r) continue;
    const model_a =
      typeof r.model_a === "string"
        ? r.model_a
        : typeof r.model_1 === "string"
          ? r.model_1
          : typeof r.m1 === "string"
            ? r.m1
            : null;
    const model_b =
      typeof r.model_b === "string"
        ? r.model_b
        : typeof r.model_2 === "string"
          ? r.model_2
          : typeof r.m2 === "string"
            ? r.m2
            : null;
    const dm_stat = asNum(r.dm_stat ?? r.dm_statistic ?? r.statistic ?? r.stat ?? r.z);
    if (!model_a || !model_b || dm_stat == null) continue;
    const p_fdr = asNum(r.p_value_fdr ?? r.p_fdr ?? r.q_value ?? r.fdr_p);
    const p_value = asNum(r.p_value ?? r.p);
    const sig =
      typeof r.significant_fdr_05 === "boolean"
        ? r.significant_fdr_05
        : typeof r.significant === "boolean"
          ? r.significant
          : (p_fdr ?? p_value ?? 1) < 0.05;
    out.push({ model_a, model_b, dm_stat, p_value, p_fdr, significant: sig });
  }
  return out;
}

function normalizeConformal(raw: unknown): ConformalRow[] {
  const out: ConformalRow[] = [];
  for (const item of asArray(raw)) {
    const r = asRecord(item);
    if (!r) continue;
    const model = typeof r.model === "string" ? r.model : null;
    if (!model) continue;
    out.push({
      model,
      alpha: asNum(r.alpha),
      target_coverage: asNum(r.target_coverage ?? r.nominal_coverage),
      empirical_coverage: asNum(r.empirical_coverage ?? r.coverage),
      avg_set_size: asNum(r.avg_set_size ?? r.mean_set_size ?? r.set_size),
      singleton_rate: asNum(r.singleton_rate ?? r.singleton_share),
    });
  }
  return out;
}

function normalizeShap(raw: unknown): ShapFeatureRow[] {
  const out: ShapFeatureRow[] = [];
  for (const item of asArray(raw)) {
    const r = asRecord(item);
    if (!r) continue;
    const feature =
      typeof r.feature === "string"
        ? r.feature
        : typeof r.name === "string"
          ? r.name
          : null;
    const importance = asNum(r.mean_abs_shap ?? r.importance ?? r.shap_importance ?? r.value);
    if (!feature || importance == null) continue;
    out.push({
      feature,
      importance,
      direction: asNum(r.mean_shap ?? r.direction),
    });
  }
  return out;
}

export default async function ArenaPage() {
  const [summaryRes, boardRaw, dmRaw, conformalRaw, shapRaw, goalRaw] = await Promise.all([
    apiGet<ArenaSummaryResponse>("/arena/summary").then(
      (v) => v,
      () => null
    ),
    fetchFirst(["/arena/leaderboard", "/arena/metrics"]),
    fetchFirst(["/arena/dm", "/arena/diebold-mariano"]),
    fetchFirst(["/arena/conformal"]),
    fetchFirst(["/explain/shap", "/arena/shap"]), fetchFirst(["/arena/goal-metrics"]),
  ]);

  const summary = summaryRes;
  const leaderboard = normalizeLeaderboard(boardRaw, summary);
  const dmRows = normalizeDm(dmRaw);
  const conformalRows = normalizeConformal(conformalRaw);
  const shapRows = normalizeShap(shapRaw);
  const goalMetrics: GoalMetricRow[] = asArray(goalRaw)
    .map((item) => {
      const r = asRecord(item);
      if (!r || typeof r.model !== "string") return null;
      return {
        model: r.model,
        n: asNum(r.n),
        poisson_deviance: asNum(r.poisson_deviance),
        mae_home_goals: asNum(r.mae_home_goals),
        mae_away_goals: asNum(r.mae_away_goals),
        mae_goals: asNum(r.mae_goals),
        mean_lambda_home: asNum(r.mean_lambda_home),
        mean_lambda_away: asNum(r.mean_lambda_away),
      };
    })
    .filter((x): x is GoalMetricRow => x !== null);

  const calRows = leaderboard.filter((r) => r.variant === (leaderboard[0]?.variant ?? "calibrated"));
  const sorted = [...calRows].sort((a, b) => a.rps - b.rps);
  const leader = sorted[0] ?? null;
  const clim = sorted.find((r) => r.model === "climatology") ?? null;
  const bestEce = sorted.reduce(
    (best, row) =>
      row.ece != null && (!best || (best.ece ?? 9) > row.ece) ? row : best,
    null as ArenaBoardRow | null
  );
  const gainVsClim =
    leader && clim ? leader.rps - clim.rps : null;

  return (
    <main className="pb-16">
      <PageHero
        title="Walk-Forward Model Arena"
        subtitle="Six models benchmarked strictly out-of-sample across 62,130 matches (2021 to 2025) using 59 pre-match features, Diebold-Mariano significance tests, and conformal prediction sets."
        kpis={[
          {
            label: "OOS Matches",
            value: fmtInt(summary?.n_oos_matches),
            sub: "Expanding window",
          },
          {
            label: "RPS Leader",
            value: summary ? fmtModelName(summary.winner_by_rps) : leader ? fmtModelName(leader.model) : "-",
            sub: `RPS ${fmtNum(summary?.winner_rps ?? leader?.rps, 5)}${gainVsClim != null ? ` (${fmtSigned(gainVsClim, 4)} vs Clim)` : ""}`,
            accent: "emerald",
          },
          {
            label: "DM Sig. Pairs",
            value: `${fmtInt(summary?.dm_significant_pairs_calibrated_fdr_05)}/${fmtInt(summary?.dm_n_pairs)}`,
            sub: "BH-FDR < 0.05",
            accent: "sky",
          },
          {
            label: "Best Calibration",
            value: bestEce ? fmtNum(bestEce.ece, 5) : "-",
            sub: bestEce ? `${fmtModelName(bestEce.model)} ECE` : "-",
            accent: "amber",
          },
        ]}
      />

      <StudioContainer>
        <ArenaDesk
          leaderboard={leaderboard}
          dmRows={dmRows}
          conformalRows={conformalRows}
          shapRows={shapRows} goalMetrics={goalMetrics}
        />
      </StudioContainer>
    </main>
  );
}