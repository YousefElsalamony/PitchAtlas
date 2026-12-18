import { fetchFirstJson, extractRows } from "@/lib/extract";
import { asNum, asRecord, fmtInt, fmtNum, fmtPVal, fmtSigned } from "@/lib/format";
import { PageHero, StudioContainer } from "@/components/StudioUI";
import { researchTabs } from "@/lib/researchTabs";
import DataTableChartDesk from "@/components/DataTableChartDesk";

export const dynamic = "force-dynamic";

type RowObj = Record<string, unknown>;

export default async function CovidStudyPage() {
  const payload = await fetchFirstJson(["/research/covid"]);
  const rec = asRecord(payload);
  const covSummary = asRecord(rec?.summary) ?? rec ?? {};
  const pooledGoals = asRecord(covSummary.pooled_goals);
  const pooledWin = asRecord(covSummary.pooled_home_win);
  const topTier = asRecord(covSummary.top_tier_pooled);
  const lowerTier = asRecord(covSummary.lower_tier_pooled);

  const rawForest: RowObj[] = extractRows(payload, ["forest"]);
  const forestRows: RowObj[] = [...rawForest]
    .sort((a, b) => (asNum(a.effect_goals_per_match) ?? 0) - (asNum(b.effect_goals_per_match) ?? 0))
    .map((r) => {
      const ciL = asNum(r.ci_low);
      const ciH = asNum(r.ci_high);
      return {
        ...r,
        matches_str: `${fmtInt(asNum(r.n_exposed))} / ${fmtInt(asNum(r.n_baseline))}`,
        base_hfa_str: fmtSigned(asNum(r.baseline_home_goal_adv), 3),
        exp_hfa_str: fmtSigned(asNum(r.exposed_home_goal_adv), 3),
        ci_range:
          ciL != null && ciH != null ? `[${fmtNum(ciL, 3)}, ${fmtNum(ciH, 3)}]` : "-",
        p_val_str: fmtPVal(asNum(r.p_value)),
      };
    });

  const winShiftPp =
    asNum(pooledWin?.pooled) != null
      ? `${fmtSigned((asNum(pooledWin?.pooled) ?? 0) * 100, 2)}pp`
      : "-";
  const caveats = typeof covSummary.caveats === "string" ? covSummary.caveats : null;

  return (
    <main className="pb-16">
      <PageHero
        title="COVID-19 Ghost Games Quasi-Experiment"
        subtitle="38-league random-effects meta-analysis isolating the causal contribution of stadium crowds to home-field advantage during behind-closed-doors fixtures."
        kpis={[
          {
            label: "Pooled Goal Effect",
            value: fmtSigned(asNum(pooledGoals?.pooled), 3),
            sub: `p=${fmtPVal(asNum(pooledGoals?.p_value))} · I\u00B2=${fmtNum(asNum(pooledGoals?.I2_percent), 1)}%`,
            accent: "rose",
          },
          {
            label: "95% CI (Goals/Match)",
            value: `[${fmtNum(asNum(pooledGoals?.ci_low), 3)}, ${fmtNum(asNum(pooledGoals?.ci_high), 3)}]`,
            sub: `Top tier ${fmtSigned(asNum(topTier?.pooled), 3)} vs Lower ${fmtSigned(asNum(lowerTier?.pooled), 3)}`,
          },
          {
            label: "Negative Leagues",
            value: `${fmtInt(asNum(covSummary.n_leagues_negative_goal_effect))}/${fmtInt(asNum(covSummary.n_leagues) ?? 38)}`,
            sub: `${fmtInt(asNum(covSummary.n_matches_exposed))} ghost vs ${fmtInt(asNum(covSummary.n_matches_baseline))} baseline`,
            accent: "amber",
          },
          {
            label: "Home Win Shift",
            value: winShiftPp,
            sub: `p=${fmtPVal(asNum(pooledWin?.p_value))} (home win probability)`,
            accent: "sky",
          },
        ]}
        tabs={researchTabs("/research/covid")}
      />

      <StudioContainer className="space-y-8">
        <DataTableChartDesk
          tableTitle="League-by-League Ghost-Game Forest Table (38 Leagues)"
          tableSubtitle="Difference in home goal advantage and home win rate between COVID-exposed matches and the two preceding baseline seasons."
          exportName="pitchatlas-research-covid-forest"
          rows={forestRows}
          columns={[
            { key: "league_code", label: "Code", align: "left", format: "text" },
            { key: "league_name", label: "League", align: "left", format: "text" },
            { key: "country", label: "Country", align: "left", format: "text" },
            { key: "matches_str", label: "Ghost / Base", align: "right", format: "text" },
            { key: "base_hfa_str", label: "Base HFA", align: "right", format: "text" },
            { key: "exp_hfa_str", label: "Ghost HFA", align: "right", format: "text" },
            {
              key: "effect_goals_per_match",
              label: "Goal Effect",
              align: "right",
              format: "signed3",
              highlightSign: true,
            },
            { key: "ci_range", label: "95% CI", align: "right", format: "text" },
            {
              key: "effect_home_win",
              label: "Win Shift",
              align: "right",
              format: "signed3",
              highlightSign: true,
            },
            { key: "p_val_str", label: "p-value", align: "right", format: "text" },
          ]}
          chart={{
            title: "Ghost-Game Treatment Effect by League (Home Goals / Match)",
            subtitle: "33 of 40 leagues recorded a decline in home goal differential without full crowds.",
            exportName: "pitchatlas-covid-forest-chart",
            labelKey: "league_code",
            valueKey: "effect_goals_per_match",
            xAxisName: "Goal Advantage Shift (Exposed - Baseline)",
            horizontal: true,
            height: 700,
            limit: 38,
          }}
        />

        {caveats && (
          <section className="studio-card p-5">
            <h3 className="text-xs font-bold uppercase tracking-wider text-text-primary">
              Methodological Note
            </h3>
            <p className="mt-1.5 text-xs leading-relaxed text-text-secondary">{caveats}</p>
          </section>
        )}
      </StudioContainer>
    </main>
  );
}