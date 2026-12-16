import { fetchFirstJson, extractRows } from "@/lib/extract";
import { asNum, asRecord, fmtInt, fmtNum } from "@/lib/format";
import { PageHero, StudioContainer } from "@/components/StudioUI";
import DataTableChartDesk from "@/components/DataTableChartDesk";

export const dynamic = "force-dynamic";

type RowObj = Record<string, unknown>;

function cleanTag(v: unknown): string {
  if (typeof v !== "string") return "-";
  return v.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export default async function CounterfactualsPage() {
  const [cfPayload, effectsPayload] = await Promise.all([
    fetchFirstJson(["/simulation/counterfactuals"]),
    fetchFirstJson(["/simulation/counterfactuals/effects"]),
  ]);

  const cfRec = asRecord(cfPayload);
  const agg = asRecord(cfRec?.aggregate) ?? {};
  const rawEffects: RowObj[] = extractRows(effectsPayload);

  const effectRows: RowObj[] = rawEffects.map((r) => ({
    ...r,
    scenario_label: cleanTag(r.scenario),
    objective_label: cleanTag(r.objective),
    chart_label: `${String(r.team ?? "")} (${String(r.league_code ?? "")} · ${cleanTag(r.scenario)})`,
  }));

  const maxAbsDelta = rawEffects.reduce(
    (m, r) => Math.max(m, Math.abs(asNum(r.delta) ?? 0)),
    0
  );
  const leaguesCount = new Set(rawEffects.map((r) => String(r.league_code ?? ""))).size;
  const scenariosCount = new Set(rawEffects.map((r) => String(r.scenario ?? ""))).size;

  const caveatsRaw = cfRec?.caveats;
  const caveats = Array.isArray(caveatsRaw)
    ? caveatsRaw.filter((c): c is string => typeof c === "string")
    : [];

  return (
    <main className="pb-16">
      <PageHero
        title="Counterfactual Season Scenarios"
        subtitle="Paired Monte Carlo experiments using common random numbers to measure exact probability shifts under alternate fixtures, HFA regimes, or club replacements."
        kpis={[
          {
            label: "Effect Rows",
            value: fmtInt(effectRows.length),
            sub: `${fmtInt(scenariosCount)} distinct scenarios`,
          },
          {
            label: "Simulations / Run",
            value: fmtInt(asNum(cfRec?.n_sims) ?? 10000),
            sub: String(cfRec?.seed_policy ?? "Common random numbers"),
            accent: "emerald",
          },
          {
            label: "Max Prob Shift",
            value: `${(maxAbsDelta * 100).toFixed(1)}pp`,
            sub: "Largest |prob_after - prob_before|",
            accent: "sky",
          },
          {
            label: "Leagues Tested",
            value: fmtInt(leaguesCount || asNum(agg.n_leagues)),
            sub: `Mean |delta|: ${fmtNum(asNum(agg.mean_abs_delta), 3)}`,
            accent: "amber",
          },
        ]}
        tabs={[
          { label: "Live 2026/27 Twins", href: "/simulation/live" },
          { label: "Historical Validation", href: "/simulation/historical" },
          { label: "Counterfactuals", href: "/simulation/counterfactuals", active: true },
        ]}
      />

      <StudioContainer className="space-y-8">
        <DataTableChartDesk
          tableTitle="Counterfactual Treatment Effects"
          tableSubtitle="Paired before-vs-after objective probabilities across all clubs and scenarios."
          exportName="pitchatlas-counterfactual-effects"
          rows={effectRows}
          columns={[
            { key: "league_code", label: "League", align: "left", format: "text" },
            { key: "scenario_label", label: "Scenario", align: "left", format: "text" },
            { key: "team", label: "Club", align: "left", format: "text" },
            { key: "focal_team", label: "Focal Club", align: "left", format: "text" },
            { key: "objective_label", label: "Objective", align: "left", format: "text" },
            { key: "prob_before", label: "Before", align: "right", format: "pct" },
            { key: "prob_after", label: "After", align: "right", format: "pct" },
            { key: "delta", label: "Delta", align: "right", format: "signed3", highlightSign: true },
          ]}
          chart={{
            title: "Largest Counterfactual Probability Shifts (Top 20 by |Delta|)",
            subtitle: "Positive green = gain under counterfactual; negative red = loss.",
            exportName: "pitchatlas-counterfactual-chart",
            labelKey: "chart_label",
            valueKey: "delta",
            xAxisName: "Probability Delta (After - Before)",
            horizontal: true,
            limit: 20,
            sortByAbs: true,
            height: 460,
          }}
        />

        {caveats.length > 0 && (
          <section className="studio-card p-5">
            <h3 className="font-mono text-xs font-bold uppercase tracking-wider text-text-primary">
              Methodological Caveats
            </h3>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-text-secondary">
              {caveats.map((c, idx) => (
                <li key={idx}>{c}</li>
              ))}
            </ul>
          </section>
        )}
      </StudioContainer>
    </main>
  );
}