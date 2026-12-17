import { fetchFirstJson, extractRows } from "@/lib/extract";
import { asNum, asRecord, fmtInt, fmtNum, fmtPct } from "@/lib/format";
import { PageHero, StudioContainer } from "@/components/StudioUI";
import DataTableChartDesk from "@/components/DataTableChartDesk";

export const dynamic = "force-dynamic";

type RowObj = Record<string, unknown>;

function fmtCaseType(v: unknown): string {
  if (v === "backtest_season") return "Full-Season Backtest";
  if (v === "historical_at_stake") return "In-Season At-Stake";
  return typeof v === "string" ? v.replace(/_/g, " ") : "-";
}

function fmtObjective(v: unknown): string {
  if (typeof v !== "string") return "-";
  return v.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export default async function HistoricalSimulationPage() {
  const [histPayload, backvalPayload] = await Promise.all([
    fetchFirstJson(["/simulation/historical"]),
    fetchFirstJson(["/simulation/backvalidation"]),
  ]);

  const histRec = asRecord(histPayload);
  const backRec = asRecord(backvalPayload);

  const overallRaw = backRec?.overall ?? histRec?.backvalidation_overall;
  const overallArr: RowObj[] = Array.isArray(overallRaw)
    ? (overallRaw as RowObj[])
    : [];

  const fullSeason = overallArr.find((r) => r.case_type === "backtest_season") ?? overallArr[0];
  const atStake = overallArr.find((r) => r.case_type === "historical_at_stake") ?? overallArr[1];

  const rawByObj: RowObj[] = extractRows(backvalPayload, ["by_objective"]);
  const rawCases: RowObj[] = extractRows(backvalPayload, ["cases"]);

  const byObjectiveRows: RowObj[] = rawByObj.map((r) => ({
    ...r,
    case_type_label: fmtCaseType(r.case_type),
    objective_label: fmtObjective(r.objective),
    chart_label: `${fmtObjective(r.objective)} (${
      r.case_type === "backtest_season" ? "Full" : "In-Season"
    })`,
    n_cases_str: fmtInt(asNum(r.n_cases)),
    mean_brier_str: fmtNum(asNum(r.mean_brier), 4),
    base_brier_str: fmtNum(asNum(r.mean_brier_uniform_base_rate), 4),
  }));

  const caseRows: RowObj[] = rawCases.map((r) => ({
    ...r,
    case_type_label: fmtCaseType(r.case_type),
    objective_label: fmtObjective(r.objective),
    checkpoint_str: `MD ${fmtInt(asNum(r.as_of_matchday))} · ${String(r.as_of_date ?? "")}`,
    rem_str: fmtInt(asNum(r.n_remaining_fixtures)),
    brier_str: fmtNum(asNum(r.brier), 4),
    base_brier_str: fmtNum(asNum(r.brier_uniform_base_rate), 4),
  }));

  const totalSeasons =
    (asNum(fullSeason?.n_cases) ?? 0) + (asNum(atStake?.n_cases) ?? 0);
  const nSims = asNum(histRec?.n_sims) ?? 10000;

  return (
    <main className="pb-16">
      <PageHero
        title="Historical Season Simulation & Backvalidation"
        subtitle="Validating Monte Carlo full-season and mid-season objective probabilities (Title, European qualification, Relegation) against realized final league tables."
        kpis={[
          {
            label: "Validated Checkpoints",
            value: fmtInt(caseRows.length),
            sub: `${fmtInt(totalSeasons)} league-seasons · ${fmtInt(nSims)} sims/run`,
          },
          {
            label: "Full-Season Brier",
            value: fmtNum(asNum(fullSeason?.mean_brier), 4),
            sub: `vs ${fmtNum(asNum(fullSeason?.mean_brier_uniform_base_rate), 4)} uniform base`,
            accent: "emerald",
          },
          {
            label: "Full-Season Skill (BSS)",
            value: fmtPct(asNum(fullSeason?.mean_brier_skill_vs_base)),
            sub: "Brier skill over uniform baseline",
            accent: "sky",
          },
          {
            label: "In-Season Skill (BSS)",
            value: fmtPct(asNum(atStake?.mean_brier_skill_vs_base)),
            sub: `Mean Brier: ${fmtNum(asNum(atStake?.mean_brier), 4)} (${fmtInt(asNum(atStake?.n_cases))} runs)`,
            accent: "amber",
          },
        ]}
        tabs={[
          { label: "Live 2026/27 Twins", href: "/simulation/live" },
          { label: "Historical Validation", href: "/simulation/historical", active: true },
          { label: "Counterfactuals", href: "/simulation/counterfactuals" },
        ]}
      />

      <StudioContainer className="space-y-8">
        <DataTableChartDesk
          tableTitle="Backvalidation Skill by Season Objective"
          tableSubtitle="Brier score and Brier Skill Score (BSS = 1 - Brier / BaseRate) across Title, Top-4/Europe, and Relegation."
          exportName="pitchatlas-backvalidation-objectives"
          rows={byObjectiveRows}
          searchable={false}
          columns={[
            { key: "case_type_label", label: "Validation Regime", align: "left", format: "text" },
            { key: "objective_label", label: "Objective", align: "left", format: "text" },
            { key: "n_cases_str", label: "Seasons", align: "right", format: "text" },
            { key: "mean_brier_str", label: "Mean Brier", align: "right", format: "text" },
            { key: "base_brier_str", label: "Uniform Base", align: "right", format: "text" },
            {
              key: "mean_brier_skill_vs_base",
              label: "Brier Skill (BSS)",
              align: "right",
              format: "pct",
            },
          ]}
          chart={{
            title: "Brier Skill Score vs Uniform Base Rate by Objective",
            subtitle: "Higher is better (100% = perfect forecast, 0% = uniform naive rate).",
            exportName: "pitchatlas-backval-objective-chart",
            labelKey: "chart_label",
            valueKey: "mean_brier_skill_vs_base",
            xAxisName: "Brier Skill Score",
            horizontal: true,
            height: 340,
          }}
        />

        <DataTableChartDesk
          tableTitle="Historical Backvalidation Checkpoints (24 Cases)"
          tableSubtitle="League-season audit trail comparing Monte Carlo forecasts at each cutoff matchday against realized final standings."
          exportName="pitchatlas-historical-cases"
          rows={caseRows}
          columns={[
            { key: "league_code", label: "League", align: "left", format: "text" },
            { key: "season_label", label: "Season", align: "left", format: "text" },
            { key: "case_type_label", label: "Regime", align: "left", format: "text" },
            { key: "checkpoint_str", label: "Cutoff", align: "left", format: "text" },
            { key: "objective_label", label: "Objective", align: "left", format: "text" },
            { key: "rem_str", label: "Rem. Matches", align: "right", format: "text" },
            { key: "brier_str", label: "Brier", align: "right", format: "text" },
            { key: "base_brier_str", label: "Base Brier", align: "right", format: "text" },
            { key: "brier_skill_vs_base", label: "Skill (BSS)", align: "right", format: "pct" },
          ]}
        />
      </StudioContainer>
    </main>
  );
}