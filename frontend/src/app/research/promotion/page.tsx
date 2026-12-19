import { fetchFirstJson, extractRows } from "@/lib/extract";
import { asNum, asRecord, fmtInt, fmtNum, fmtPct, fmtSigned } from "@/lib/format";
import { PageHero, StudioContainer } from "@/components/StudioUI";
import { researchTabs } from "@/lib/researchTabs";
import DataTableChartDesk from "@/components/DataTableChartDesk";

export const dynamic = "force-dynamic";

type RowObj = Record<string, unknown>;

function fmtEventTime(t: number | null): string {
  if (t === -1) return "t = -1 (Pre-Promotion)";
  if (t === 0) return "t = 0 (Year 1 Promoted)";
  if (t != null && t > 0) return `t = +${t} (Year ${t + 1})`;
  return "-";
}

export default async function PromotionStudyPage() {
  const payload = await fetchFirstJson(["/research/promotion"]);
  const rec = asRecord(payload);
  const proSummary = asRecord(rec?.summary) ?? rec ?? {};
  const paired = asRecord(proSummary.pre_to_first_paired);
  const survival = asRecord(proSummary.survival);

  const rawEvents: RowObj[] = extractRows(payload, ["event_study"]);
  const rawLeagues: RowObj[] = extractRows(payload, ["by_target_league"]);
  const rawTiers: RowObj[] = extractRows(payload, ["by_tier"]);

  const eventRows: RowObj[] = rawEvents.map((r) => ({
    ...r,
    event_label: fmtEventTime(asNum(r.event_time)),
    n_events_str: fmtInt(asNum(r.n_events)),
    mean_ppg_str: fmtNum(asNum(r.mean_ppg), 3),
    se_str: fmtNum(asNum(r.se_ppg_vs_league), 4),
  }));

  const leagueRows: RowObj[] = [...rawLeagues]
    .sort((a, b) => (asNum(a.mean_ppg_vs_league) ?? 0) - (asNum(b.mean_ppg_vs_league) ?? 0))
    .map((r) => ({
      ...r,
      tier_str: `Tier ${fmtInt(asNum(r.promoted_tier))}`,
      n_promotions_str: fmtInt(asNum(r.n_promotions)),
      mean_ppg_str: fmtNum(asNum(r.mean_ppg), 3),
    }));

  const tierRows: RowObj[] = rawTiers.map((r) => ({
    ...r,
    tier_str: `Tier ${fmtInt(asNum(r.promoted_tier))}`,
    event_label: fmtEventTime(asNum(r.event_time)),
    n_events_str: fmtInt(asNum(r.n_events)),
    mean_ppg_str: fmtNum(asNum(r.mean_ppg), 3),
  }));

  const caveats = typeof proSummary.caveats === "string" ? proSummary.caveats : null;

  return (
    <main className="pb-16">
      <PageHero
        title="Promotion Shock & Multi-Season Survival"
        subtitle="Event-study analysis of 819 promotion transitions across six European national football pyramids measuring the immediate PPG cliff and 3-season retention."
        kpis={[
          {
            label: "Promotion Events",
            value: fmtInt(asNum(proSummary.n_promotion_events)),
            sub: "England, Scotland, Germany, Italy, Spain, France",
          },
          {
            label: "Mean PPG Cliff",
            value: fmtSigned(asNum(paired?.mean_ppg_drop), 3),
            sub: `${fmtNum(asNum(paired?.mean_ppg_pre), 2)} \u2192 ${fmtNum(asNum(paired?.mean_ppg_first), 2)} PPG (t=${fmtNum(asNum(paired?.t_ppg_drop), 1)})`,
            accent: "rose",
          },
          {
            label: "Year-1 Retention",
            value: fmtPct(asNum(survival?.share_still_in_promoted_league_year1)),
            sub: `${fmtPct(asNum(survival?.share_left_promoted_league_year1))} exited in Year 1`,
            accent: "emerald",
          },
          {
            label: "Relegated <= 3 Yrs",
            value: fmtPct(asNum(survival?.share_relegated_within_3_seasons)),
            sub: `Across ${fmtInt(asNum(survival?.n_events_observed_late_window))} tracked cohorts`,
            accent: "amber",
          },
        ]}
        tabs={researchTabs("/research/promotion")}
      />

      <StudioContainer className="space-y-8">
        <DataTableChartDesk
          tableTitle="Promotion Event-Study Trajectory (t = -1 to t = +3)"
          tableSubtitle="Points per game relative to league average before and after step-up promotion."
          exportName="pitchatlas-promotion-event-study"
          rows={eventRows}
          searchable={false}
          columns={[
            { key: "event_label", label: "Event Window", align: "left", format: "text" },
            { key: "n_events_str", label: "Clubs", align: "right", format: "text" },
            { key: "mean_ppg_str", label: "Mean PPG", align: "right", format: "text" },
            {
              key: "mean_ppg_vs_league",
              label: "PPG vs League",
              align: "right",
              format: "signed3",
              highlightSign: true,
            },
            { key: "se_str", label: "Std Err", align: "right", format: "text" },
            {
              key: "mean_gd_pg",
              label: "GD / Match",
              align: "right",
              format: "signed3",
              highlightSign: true,
            },
            { key: "share_same_league", label: "Still in Tier", align: "right", format: "pct" },
          ]}
          chart={{
            title: "Relative Points-Per-Game Around Promotion (PPG vs League Mean)",
            subtitle: "Promoted clubs swing from +0.505 above lower-tier mean to -0.206 below top-tier mean in Year 1.",
            exportName: "pitchatlas-promotion-event-chart",
            labelKey: "event_label",
            valueKey: "mean_ppg_vs_league",
            horizontal: false,
            height: 310,
          }}
        />

        <DataTableChartDesk
          tableTitle="Year-1 Promotion Shock by Receiving League (11 Divisions)"
          tableSubtitle="Premier League (E0) exhibits the steepest promotion cliff (-0.381 PPG vs league average)."
          exportName="pitchatlas-promotion-by-league"
          rows={leagueRows}
          searchable={false}
          columns={[
            { key: "promoted_league_code", label: "Target League", align: "left", format: "text" },
            { key: "tier_str", label: "Tier", align: "left", format: "text" },
            { key: "n_promotions_str", label: "Promotions", align: "right", format: "text" },
            { key: "mean_ppg_str", label: "Year-1 PPG", align: "right", format: "text" },
            {
              key: "mean_ppg_vs_league",
              label: "PPG vs League",
              align: "right",
              format: "signed3",
              highlightSign: true,
            },
          ]}
          chart={{
            title: "Year-1 Promotion Cliff by Receiving Division (PPG vs League Mean)",
            exportName: "pitchatlas-promotion-league-chart",
            labelKey: "promoted_league_code",
            valueKey: "mean_ppg_vs_league",
            xAxisName: "Year-1 PPG minus League Mean",
            horizontal: true,
            height: 360,
            limit: 15,
          }}
        />

        <DataTableChartDesk
          tableTitle="Event-Study Breakdown by Pyramid Tier"
          tableSubtitle="Comparing Tier 1 top-flight promotions against lower-pyramid transitions."
          exportName="pitchatlas-promotion-by-tier"
          rows={tierRows}
          columns={[
            { key: "tier_str", label: "Promoted Tier", align: "left", format: "text" },
            { key: "event_label", label: "Event Window", align: "left", format: "text" },
            { key: "n_events_str", label: "Clubs", align: "right", format: "text" },
            { key: "mean_ppg_str", label: "Mean PPG", align: "right", format: "text" },
            {
              key: "mean_ppg_vs_league",
              label: "PPG vs League",
              align: "right",
              format: "signed3",
              highlightSign: true,
            },
            { key: "share_same_league", label: "Still in Tier", align: "right", format: "pct" },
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