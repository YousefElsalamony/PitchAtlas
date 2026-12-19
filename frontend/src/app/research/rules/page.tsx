import { apiGet } from "@/lib/api";
import type { RulesResponse } from "@/lib/types";
import { asRecord, fmtInt, fmtPVal, fmtSigned } from "@/lib/format";
import { PageHero, StudioContainer } from "@/components/StudioUI";
import { researchTabs } from "@/lib/researchTabs";
import DataTableChartDesk from "@/components/DataTableChartDesk";

export const dynamic = "force-dynamic";

export default async function RulesStudyPage() {
  const rules = await apiGet<RulesResponse>("/research/rules").catch(() => null);

  const varRows = (rules?.var_did ?? []).map((r) => ({
    ...r,
    outcome_label: r.outcome.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()),
  }));
  const subsRaw = asRecord(rules)?.five_subs_did ?? asRecord(rules)?.subs_did;
  const subsRows = Array.isArray(subsRaw)
    ? subsRaw
        .map((item) => asRecord(item))
        .filter((x): x is Record<string, unknown> => x !== null)
        .map((r) => ({
          ...r,
          outcome_label: String(r.outcome ?? "")
            .replace(/_/g, " ")
            .replace(/\b\w/g, (c) => c.toUpperCase()),
        }))
    : [];

  const varFoul = rules?.var_did?.find((r) => r.outcome === "home_fouls_diff") ?? null;

  return (
    <main className="pb-16">
      <PageHero
        title="VAR & Five-Substitutions Rule Shocks"
        subtitle="Staggered difference-in-differences estimates of Video Assistant Referee adoption and the permanent five-substitution law."
        kpis={[
          {
            label: "VAR Sample",
            value: fmtInt(rules?.summary?.var_sample_matches),
            sub: "Matched fixtures",
          },
          {
            label: "Home Foul Diff (VAR)",
            value: fmtSigned(varFoul?.coef, 3),
            sub: `p=${fmtPVal(varFoul?.p_value)}`,
            accent: "rose",
          },
          {
            label: "VAR Outcomes Tested",
            value: fmtInt(varRows.length),
            sub: "League & season FE",
            accent: "sky",
          },
          {
            label: "5-Subs Outcomes",
            value: fmtInt(subsRows.length),
            sub: "Post-2020 adoption",
            accent: "emerald",
          },
        ]}
        tabs={researchTabs("/research/rules")}
      />

      <StudioContainer className="space-y-8">
        <DataTableChartDesk
          tableTitle="VAR Staggered Difference-in-Differences Estimates"
          tableSubtitle="Two-way fixed effects coefficients with 95% confidence intervals."
          exportName="pitchatlas-research-var"
          rows={varRows}
          columns={[
            { key: "outcome_label", label: "Outcome", align: "left", format: "text" },
            { key: "coef", label: "DiD Coef", align: "right", format: "signed4", highlightSign: true },
            { key: "ci_low", label: "95% CI Low", align: "right", format: "dec4" },
            { key: "ci_high", label: "95% CI High", align: "right", format: "dec4" },
            { key: "p_value", label: "p-value", align: "right", format: "pval" },
          ]}
          chart={{
            title: "VAR Estimated Treatment Effects",
            exportName: "pitchatlas-var-did-chart",
            labelKey: "outcome_label",
            valueKey: "coef",
            horizontal: true,
            height: 300,
          }}
        />

        {subsRows.length > 0 && (
          <DataTableChartDesk
            tableTitle="Five-Substitutions Staggered DiD Estimates"
            tableSubtitle="Structural impact of expanding matchday substitutions from 3 to 5."
            exportName="pitchatlas-research-5subs"
            rows={subsRows}
            columns={[
              { key: "outcome_label", label: "Outcome", align: "left", format: "text" },
              { key: "coef", label: "DiD Coef", align: "right", format: "signed4", highlightSign: true },
              { key: "ci_low", label: "95% CI Low", align: "right", format: "dec4" },
              { key: "ci_high", label: "95% CI High", align: "right", format: "dec4" },
              { key: "p_value", label: "p-value", align: "right", format: "pval" },
            ]}
          />
        )}
      </StudioContainer>
    </main>
  );
}