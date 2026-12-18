import { fetchFirstJson, extractRows } from "@/lib/extract";
import { asNum, asRecord, fmtInt, fmtNum, fmtPVal, fmtSigned } from "@/lib/format";
import { PageHero, StudioContainer } from "@/components/StudioUI";
import { researchTabs } from "@/lib/researchTabs";
import DataTableChartDesk from "@/components/DataTableChartDesk";

export const dynamic = "force-dynamic";

type RowObj = Record<string, unknown>;

export default async function HomeAdvantageStudyPage() {
  const payload = await fetchFirstJson(["/research/home-advantage"]);
  const rec = asRecord(payload);
  const sumHfa = asRecord(rec?.summary) ?? rec ?? {};
  const meta = asRecord(sumHfa.league_slope_meta);
  const trough = asRecord(sumHfa.trough_home_goal_advantage);

  const rawTrends: RowObj[] = extractRows(payload, ["league_trends"]);
  const rawSeasons: RowObj[] = extractRows(payload, ["season"]);

  const trendRows: RowObj[] = [...rawTrends]
    .sort((a, b) => (asNum(a.slope_per_decade) ?? 0) - (asNum(b.slope_per_decade) ?? 0))
    .map((r) => {
      const ciL = asNum(r.ci_low);
      const ciH = asNum(r.ci_high);
      const sig = r.sig_fdr_05 === true;
      return {
        ...r,
        n_seasons_str: fmtInt(asNum(r.n_seasons)),
        mean_hfa_str: fmtSigned(asNum(r.mean_home_goal_advantage), 3),
        ci_range:
          ciL != null && ciH != null ? `[${fmtNum(ciL, 3)}, ${fmtNum(ciH, 3)}]` : "-",
        p_val_str: fmtPVal(asNum(r.p_value)),
        q_val_str: fmtPVal(asNum(r.q_value_fdr)),
        sig_label: sig ? "Yes (FDR<0.05)" : "No",
      };
    });

  const seasonRows: RowObj[] = rawSeasons.map((r) => ({
    ...r,
    n_leagues_str: fmtInt(asNum(r.n_leagues)),
    n_matches_str: fmtInt(asNum(r.n_matches)),
    avg_goals_str: fmtNum(asNum(r.avg_goals), 2),
  }));

  const first10 = asNum(sumHfa.first10_mean_home_goal_advantage);
  const last10 = asNum(sumHfa.last10_mean_home_goal_advantage);
  const caveats = typeof sumHfa.caveats === "string" ? sumHfa.caveats : null;

  return (
    <main className="pb-16">
      <PageHero
        title="Home-Field Advantage Decay (1995 to 2026)"
        subtitle="DerSimonian-Laird random-effects meta-analysis of league-level home goal differential trends across 32 seasons and 294,720 matches."
        kpis={[
          {
            label: "Pooled Slope",
            value: `${fmtSigned(asNum(meta?.pooled), 4)}/dec`,
            sub: `p=${fmtPVal(asNum(meta?.p_value))} (DL random effects)`,
            accent: "rose",
          },
          {
            label: "95% CI (Goals/Dec)",
            value: `[${fmtNum(asNum(meta?.ci_low), 3)}, ${fmtNum(asNum(meta?.ci_high), 3)}]`,
            sub: `Heterogeneity I\u00B2 = ${fmtNum(asNum(meta?.I2_percent), 1)}%`,
          },
          {
            label: "Declining Leagues",
            value: `${fmtInt(asNum(sumHfa.n_leagues_negative_slope))}/${fmtInt(asNum(sumHfa.n_leagues) ?? 38)}`,
            sub: `${fmtInt(asNum(sumHfa.n_leagues_trend_sig_fdr_05))} significant after FDR`,
            accent: "amber",
          },
          {
            label: "First 10 vs Last 10 Yrs",
            value: `+${fmtNum(first10, 3)} \u2192 +${fmtNum(last10, 3)}`,
            sub: trough
              ? `Trough: +${fmtNum(asNum(trough.value), 3)} (${String(trough.season ?? "2020")})`
              : "Mean home goal advantage",
            accent: "sky",
          },
        ]}
        tabs={researchTabs("/research/home-advantage")}
      />

      <StudioContainer className="space-y-8">
        <DataTableChartDesk
          tableTitle="League-Level Home Advantage Trends (38 Leagues)"
          tableSubtitle="Linear slope per decade, 95% confidence interval, and Benjamini-Hochberg FDR significance."
          exportName="pitchatlas-research-hfa-trends"
          rows={trendRows}
          columns={[
            { key: "league_code", label: "League", align: "left", format: "text" },
            { key: "country", label: "Country", align: "left", format: "text" },
            { key: "n_seasons_str", label: "Seasons", align: "right", format: "text" },
            { key: "mean_hfa_str", label: "Mean HFA", align: "right", format: "text" },
            {
              key: "slope_per_decade",
              label: "Slope / Dec",
              align: "right",
              format: "signed3",
              highlightSign: true,
            },
            { key: "ci_range", label: "95% CI", align: "right", format: "text" },
            { key: "p_val_str", label: "p-value", align: "right", format: "text" },
            { key: "q_val_str", label: "FDR q", align: "right", format: "text" },
            { key: "sig_label", label: "FDR Sig", align: "left", format: "text" },
          ]}
          chart={{
            title: "Home Advantage Slope by League (Goals / Decade)",
            subtitle: "Sorted from steepest home-advantage erosion (left/top) to increase.",
            exportName: "pitchatlas-hfa-trends-chart",
            labelKey: "league_code",
            valueKey: "slope_per_decade",
            xAxisName: "Slope (Home Goals / Decade)",
            horizontal: true,
            height: 700,
            limit: 38,
          }}
        />

        <DataTableChartDesk
          tableTitle="Season-by-Season Global Home Advantage Panel (32 Seasons)"
          tableSubtitle="Annual pooled home goal advantage, win/draw/away split, and scoring rate from 1995/96 through 2026."
          exportName="pitchatlas-research-hfa-seasons"
          rows={seasonRows}
          columns={[
            { key: "season_label", label: "Season", align: "left", format: "text" },
            { key: "n_leagues_str", label: "Leagues", align: "right", format: "text" },
            { key: "n_matches_str", label: "Matches", align: "right", format: "text" },
            {
              key: "home_goal_advantage",
              label: "Home GD Adv",
              align: "right",
              format: "signed3",
              highlightSign: true,
            },
            { key: "home_win_pct", label: "Home Win", align: "right", format: "pct" },
            { key: "draw_pct", label: "Draw", align: "right", format: "pct" },
            { key: "away_win_pct", label: "Away Win", align: "right", format: "pct" },
            { key: "home_pts_share", label: "Home Pts Share", align: "right", format: "pct" },
            { key: "avg_goals_str", label: "Goals / Match", align: "right", format: "text" },
          ]}
          chart={{
            title: "Annual Home Goal Differential Trajectory (1995/96 to 2026)",
            subtitle: "Note the sharp COVID-19 ghost-game trough in 2020 (+0.201 goals/match).",
            exportName: "pitchatlas-hfa-season-chart",
            labelKey: "season_label",
            valueKey: "home_goal_advantage",
            horizontal: false,
            height: 320,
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