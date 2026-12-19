import { fetchFirstJson, extractRows } from "@/lib/extract";
import { asNum, asRecord, fmtInt, fmtNum, fmtPVal, fmtSigned } from "@/lib/format";
import { PageHero, StudioContainer } from "@/components/StudioUI";
import { researchTabs } from "@/lib/researchTabs";
import DataTableChartDesk from "@/components/DataTableChartDesk";

export const dynamic = "force-dynamic";

type RowObj = Record<string, unknown>;

export default async function RefereeStudyPage() {
  const payload = await fetchFirstJson(["/research/referee"]);
  const rec = asRecord(payload);
  const sum = asRecord(rec?.summary) ?? rec ?? {};
  const vc = asRecord(sum.variance_components);
  const wls = asRecord(sum.home_win_on_eb_card_bias_wls);

  const rawRefs: RowObj[] = extractRows(payload, ["referees"]);
  const mostHome: RowObj[] = Array.isArray(sum.top10_most_home_biased)
    ? (sum.top10_most_home_biased as RowObj[])
    : [];
  const leastHome: RowObj[] = Array.isArray(sum.top10_least_home_biased)
    ? (sum.top10_least_home_biased as RowObj[])
    : [];

  const combinedExtremes: RowObj[] = [
    ...leastHome.map((r): RowObj => ({ ...r, tail_group: "Most Away-Card Heavy" })),
    ...mostHome.map((r): RowObj => ({ ...r, tail_group: "Most Home-Card Heavy" })),
  ];

  const extremeRows: RowObj[] = combinedExtremes
    .sort((a, b) => (asNum(a.eb_card_diff) ?? 0) - (asNum(b.eb_card_diff) ?? 0))
    .map((r): RowObj => ({
      ...r,
      label_short: `${String(r.referee ?? "")} (${String(r.primary_league ?? "")})`,
      n_matches_str: fmtInt(asNum(r.n_matches)),
    }));

  const refRows: RowObj[] = [...rawRefs]
    .sort((a, b) => (asNum(b.n_matches) ?? 0) - (asNum(a.n_matches) ?? 0))
    .map((r) => ({
      ...r,
      n_matches_str: fmtInt(asNum(r.n_matches)),
      total_cards_str: fmtNum(asNum(r.mean_total_cards), 2),
      p_val_str: fmtPVal(asNum(r.p_vs_grand)),
    }));

  const iccPct = asNum(vc?.icc) != null ? `${fmtNum((asNum(vc?.icc) ?? 0) * 100, 2)}%` : "-";
  const caveats = typeof sum.caveats === "string" ? sum.caveats : null;

  return (
    <main className="pb-16">
      <PageHero
        title="British Referee Disciplinary Bias Lab"
        subtitle="Empirical-Bayes shrinkage estimation of home-minus-away card differentials across 558 British match officials and 72,949 matches."
        kpis={[
          {
            label: "Grand Mean Card Diff",
            value: fmtSigned(asNum(sum.grand_mean_card_diff), 3),
            sub: `Home minus away cards (${fmtInt(asNum(sum.n_matches))} matches)`,
            accent: "rose",
          },
          {
            label: "Between-Referee ICC",
            value: iccPct,
            sub: `EB SD: ${fmtNum(asNum(sum.sd_referee_eb_card_diff), 3)} · P95\u2013P05: ${fmtNum(asNum(sum.p95_minus_p05_eb_card_diff), 3)}`,
          },
          {
            label: "WLS Home-Win Slope",
            value: fmtSigned(asNum(wls?.slope), 3),
            sub: `p=${fmtPVal(asNum(wls?.p_value))} (card bias vs home win)`,
            accent: "amber",
          },
          {
            label: "Officials Analysed",
            value: fmtInt(asNum(sum.n_referees_analysed)),
            sub: `Of ${fmtInt(asNum(sum.n_referees_total))} total (min ${fmtInt(asNum(sum.min_matches))} matches)`,
            accent: "sky",
          },
        ]}
        tabs={researchTabs("/research/referee")}
      />

      <StudioContainer className="space-y-8">
        {extremeRows.length > 0 && (
          <DataTableChartDesk
            tableTitle="Extreme Tails: Top 10 & Bottom 10 Officials by Empirical-Bayes Card Bias"
            tableSubtitle="More negative = penalizes away side more heavily than home side; values closer to 0 = closer to neutral disciplinary balance."
            exportName="pitchatlas-referee-extremes"
            rows={extremeRows}
            searchable={false}
            columns={[
              { key: "referee", label: "Referee", align: "left", format: "text" },
              { key: "primary_league", label: "League", align: "left", format: "text" },
              { key: "referee_country", label: "Nation", align: "left", format: "text" },
              { key: "tail_group", label: "Tail", align: "left", format: "text" },
              { key: "n_matches_str", label: "Matches", align: "right", format: "text" },
              { key: "mean_card_diff", label: "Raw Card Diff", align: "right", format: "signed3" },
              {
                key: "eb_card_diff",
                label: "EB Card Diff",
                align: "right",
                format: "signed3",
                highlightSign: true,
              },
              { key: "shrinkage_reliability", label: "Reliability", align: "right", format: "pct" },
              { key: "mean_home_win", label: "Home Win %", align: "right", format: "pct" },
            ]}
            chart={{
              title: "Empirical-Bayes Card Differential Spectrum (20 Extreme Officials)",
              subtitle: "Shrunk home-minus-away card points (grand mean = -0.378).",
              exportName: "pitchatlas-referee-spectrum-chart",
              labelKey: "label_short",
              valueKey: "eb_card_diff",
              xAxisName: "EB Card Differential (Home - Away)",
              horizontal: true,
              height: 460,
              limit: 20,
            }}
          />
        )}

        <DataTableChartDesk
          tableTitle="Complete British Referee Directory (558 Officials)"
          tableSubtitle="Sorted by match volume. Search any official, league (E0..SC3), or nation."
          exportName="pitchatlas-research-referees"
          rows={refRows}
          columns={[
            { key: "referee", label: "Referee", align: "left", format: "text" },
            { key: "primary_league", label: "League", align: "left", format: "text" },
            { key: "referee_country", label: "Nation", align: "left", format: "text" },
            { key: "n_matches_str", label: "Matches", align: "right", format: "text" },
            { key: "mean_card_diff", label: "Raw Diff", align: "right", format: "signed3" },
            {
              key: "eb_card_diff",
              label: "EB Card Diff",
              align: "right",
              format: "signed3",
              highlightSign: true,
            },
            { key: "shrinkage_reliability", label: "Reliability", align: "right", format: "pct" },
            { key: "mean_home_win", label: "Home Win %", align: "right", format: "pct" },
            { key: "total_cards_str", label: "Cards/M", align: "right", format: "text" },
            { key: "p_val_str", label: "p vs Grand", align: "right", format: "text" },
          ]}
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