import Link from "next/link";
import { fetchFirstJson } from "@/lib/extract";
import { asNum, asRecord, fmtInt, fmtPct, fmtPVal, fmtSigned } from "@/lib/format";
import { PageHero, StudioContainer } from "@/components/StudioUI";
import { researchTabs } from "@/lib/researchTabs";

export const dynamic = "force-dynamic";

function findRuleMetric(obj: unknown, outcomeRx: RegExp, keyRx: RegExp): number | null {
  if (!obj || typeof obj !== "object") return null;

  if (Array.isArray(obj)) {
    for (const item of obj) {
      if (item && typeof item === "object" && !Array.isArray(item)) {
        const rec = item as Record<string, unknown>;
        const label = String(rec.outcome ?? rec.metric ?? rec.variable ?? rec.name ?? "");
        if (outcomeRx.test(label)) {
          const val =
            asNum(rec.coef) ??
            asNum(rec.diff) ??
            asNum(rec.delta) ??
            asNum(rec.shift) ??
            asNum(rec.effect) ??
            asNum(rec.change);
          if (val != null) return val;
        }
      }
    }
    return null;
  }

  const rec = obj as Record<string, unknown>;
  for (const [k, v] of Object.entries(rec)) {
    if (keyRx.test(k)) {
      const n = asNum(v);
      if (n != null) return n;
      if (v && typeof v === "object") {
        const sub = v as Record<string, unknown>;
        const inner =
          asNum(sub.coef) ??
          asNum(sub.diff) ??
          asNum(sub.delta) ??
          asNum(sub.pooled) ??
          asNum(sub.effect);
        if (inner != null) return inner;
      }
    }
  }

  for (const v of Object.values(rec)) {
    if (v && typeof v === "object") {
      const found = findRuleMetric(v, outcomeRx, keyRx);
      if (found != null) return found;
    }
  }
  return null;
}

export default async function ResearchHubPage() {
  const [summaryRaw, rulesRaw] = await Promise.all([
    fetchFirstJson(["/research/summary"]),
    fetchFirstJson(["/research/rules"]),
  ]);

  const s = asRecord(summaryRaw) ?? {};
  const hfa = asRecord(s.home_advantage) ?? {};
  const hfaMeta = asRecord(hfa.league_slope_meta) ?? {};
  const cov = asRecord(s.covid) ?? {};
  const covGoals = asRecord(cov.pooled_goals) ?? {};
  const ref = asRecord(s.referee) ?? {};
  const refWls = asRecord(ref.home_win_on_eb_card_bias_wls) ?? {};
  const pro = asRecord(s.promotion) ?? {};
  const proPaired = asRecord(pro.pre_to_first_paired) ?? {};
  const proSurv = asRecord(pro.survival) ?? {};

  const rulesSource = rulesRaw ?? s.rules ?? {};
  const ruleHomeShift = findRuleMetric(
    rulesSource,
    /home.*win|goal|pts/i,
    /(home_win|goal|scoring).*(shift|diff|delta|effect|coef)|^(delta|shift)_home_win/i
  );
  const ruleDrawShift = findRuleMetric(
    rulesSource,
    /draw/i,
    /draw.*(shift|diff|delta|effect|coef)|^(delta|shift)_draw/i
  );

  const studies = [
    {
      num: "01",
      title: "Home-Field Advantage Decay (1995 to 2026)",
      desc: "DerSimonian-Laird random-effects meta-analysis across 40 leagues and 32 seasons showing steady global erosion of home goal differential.",
      href: "/research/home-advantage",
      tag: "Meta-Analysis",
      metrics: [
        { label: "Pooled Slope", value: `${fmtSigned(asNum(hfaMeta.pooled), 4)}/dec`, accent: "text-accent-rose" },
        { label: "p-value", value: fmtPVal(asNum(hfaMeta.p_value)), accent: "text-text-primary" },
        { label: "Declining Leagues", value: `${fmtInt(asNum(hfa.n_leagues_negative_slope))}/38`, accent: "text-accent-emerald" },
      ],
    },
    {
      num: "02",
      title: "COVID-19 Ghost Games Experiment",
      desc: "38-league quasi-experiment isolating the causal contribution of stadium crowds by contrasting empty-stadium matches against baseline seasons.",
      href: "/research/covid",
      tag: "Quasi-Experiment",
      metrics: [
        { label: "Pooled Goal Effect", value: fmtSigned(asNum(covGoals.pooled), 3), accent: "text-accent-rose" },
        { label: "p-value", value: fmtPVal(asNum(covGoals.p_value)), accent: "text-text-primary" },
        { label: "Negative Leagues", value: `${fmtInt(asNum(cov.n_leagues_negative_goal_effect))}/38`, accent: "text-accent-gold" },
      ],
    },
    {
      num: "03",
      title: "British Referee Disciplinary Bias Lab",
      desc: "Empirical-Bayes shrinkage of home-minus-away card differentials across 558 officials and 72,949 matches.",
      href: "/research/referee",
      tag: "Empirical Bayes",
      metrics: [
        { label: "Grand Card Diff", value: fmtSigned(asNum(ref.grand_mean_card_diff), 3), accent: "text-accent-rose" },
        { label: "WLS Home-Win Slope", value: fmtSigned(asNum(refWls.slope), 3), accent: "text-accent-sky" },
        { label: "Officials Analysed", value: fmtInt(asNum(ref.n_referees_analysed)), accent: "text-accent-emerald" },
      ],
    },
    {
      num: "04",
      title: "Promotion Shock & Multi-Season Survival",
      desc: "Event-study across 819 promotion transitions in six European national pyramids measuring the immediate PPG cliff and 3-year survival.",
      href: "/research/promotion",
      tag: "Event Study",
      metrics: [
        { label: "Mean PPG Drop", value: fmtSigned(asNum(proPaired.mean_ppg_drop), 3), accent: "text-accent-rose" },
        { label: "Year-1 Retention", value: fmtPct(asNum(proSurv.share_still_in_promoted_league_year1)), accent: "text-accent-emerald" },
        { label: "Relegated <= 3 Yrs", value: fmtPct(asNum(proSurv.share_relegated_within_3_seasons)), accent: "text-accent-gold" },
      ],
    },
    {
      num: "05",
      title: "Rules, 5-Sub & 3-Point Era Shocks",
      desc: "Econometric analysis of football law changes (3-points-for-a-win, VAR, 5-substitutions) on draw rates, scoring intensity, and home dominance.",
      href: "/research/rules",
      tag: "Policy Econometrics",
      metrics: [
        {
          label: "Primary Shift",
          value: ruleHomeShift != null ? fmtSigned(ruleHomeShift, 3) : "Active",
          accent: "text-accent-sky",
        },
        {
          label: "Draw Rate Shift",
          value: ruleDrawShift != null ? fmtSigned(ruleDrawShift, 3) : "Inspect",
          accent: "text-accent-gold",
        },
        {
          label: "Full Econometrics",
          value: "Explore \u2192",
          accent: "text-accent-emerald",
        },
      ],
    },
  ];

  return (
    <main className="pb-16">
      <PageHero
        title="Causal & Empirical Sports-Science Lab"
        subtitle="Five peer-review-grade quantitative studies built on 508,788 reconciled football matches spanning 1993 through 2026."
        kpis={[
          { label: "Published Studies", value: "5", sub: "Interactive datasets & charts" },
          { label: "Matches Analysed", value: "508,788", sub: "40 leagues · 32 seasons", accent: "emerald" },
          { label: "Meta-Analysis HFA", value: `${fmtSigned(asNum(hfaMeta.pooled), 4)}/dec`, sub: "Global home-advantage decay", accent: "rose" },
          { label: "Ghost-Game Crowd Effect", value: fmtSigned(asNum(covGoals.pooled), 3), sub: "Goals/match without fans", accent: "amber" },
        ]}
        tabs={researchTabs("/research")}
      />

      <StudioContainer>
        <div className="grid gap-5 md:grid-cols-2">
          {studies.map((st) => (
            <Link
              key={st.href}
              href={st.href}
              className="studio-card group flex flex-col justify-between p-6 transition-all duration-200 hover:-translate-y-0.5 hover:border-accent-emerald"
            >
              <div>
                <div className="flex items-center justify-between gap-2">
                  <span className="rounded-md bg-accent-emerald-soft px-2 py-0.5 text-[10.5px] font-bold uppercase tracking-wider text-accent-emerald">
                    Study {st.num} · {st.tag}
                  </span>
                  <span className="text-xs font-semibold text-accent-emerald transition-transform group-hover:translate-x-1">
                    Open Study &rarr;
                  </span>
                </div>

                <h2 className="mt-3 font-display text-lg font-bold text-text-primary group-hover:text-accent-emerald">
                  {st.title}
                </h2>
                <p className="mt-1.5 text-xs leading-relaxed text-text-muted">
                  {st.desc}
                </p>
              </div>

              <div className="mt-5 grid grid-cols-3 gap-2 border-t border-border-subtle pt-4">
                {st.metrics.map((m) => (
                  <div key={m.label}>
                    <div className="text-[10px] font-semibold uppercase tracking-wider text-text-muted">
                      {m.label}
                    </div>
                    <div className={`num mt-0.5 text-sm font-bold ${m.accent}`}>
                      {m.value}
                    </div>
                  </div>
                ))}
              </div>
            </Link>
          ))}
        </div>
      </StudioContainer>
    </main>
  );
}