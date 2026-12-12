import Link from "next/link";
import { apiUrl } from "@/lib/config";
import { OpenAuditButton } from "./QuickTriggers";
import { PitchAtlasMark } from "./PitchAtlasLogo";

const LINK_CLASS = "text-text-secondary transition-colors hover:text-accent-emerald";

export default function SiteFooter() {
  const docsHref = apiUrl("/docs");

  return (
    <footer className="border-t border-border-subtle bg-surface text-text-secondary">
      <div className="mx-auto grid max-w-[1380px] gap-10 px-5 py-12 md:grid-cols-[1.7fr_1fr_1fr_1fr] md:px-8">
        <div>
          <div className="flex items-center gap-2.5">
            <PitchAtlasMark size={28} idPrefix="ftr" />
            <span className="font-display text-xl font-bold tracking-tight text-text-primary">
              Pitch<span className="text-accent-emerald">Atlas</span>
            </span>
          </div>
          <p className="mt-3 max-w-sm text-sm leading-relaxed text-text-muted">
            Read-only football analytics platform covering 40 leagues, 1,290 clubs,
            62,130 walk-forward out-of-sample evaluations, and five econometric studies.
          </p>
          <div className="mt-4 flex flex-wrap items-center gap-2 font-mono text-[10px] uppercase tracking-wider">
            <span className="rounded border border-border-subtle bg-subtle px-2.5 py-1 text-text-secondary">
              v1.0.0
            </span>
            <OpenAuditButton
              label={"Leakage Audit \u2192"}
              className="rounded border border-accent-emerald/40 bg-accent-emerald-soft px-2.5 py-1 text-accent-emerald transition-colors hover:border-accent-emerald"
            />
          </div>
        </div>

        <nav aria-label="Platform">
          <h2 className="mb-3 font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-text-muted">
            Platform
          </h2>
          <ul className="space-y-2 text-sm text-text-secondary">
            <li><Link href="/observatory" className={LINK_CLASS}>Atlas Observatory</Link>
          <Link href="/international" className="text-xs font-medium text-text-secondary transition-colors hover:text-text-primary">Nations</Link></li>
            <li><Link href="/ratings" className={LINK_CLASS}>Global Club Ratings</Link></li>
            <li><Link href="/ratings/leagues" className={LINK_CLASS}>Leagues &amp; Dixon-Coles</Link></li>
            <li><Link href="/arena" className={LINK_CLASS}>Model Arena</Link></li>
          </ul>
        </nav>

        <nav aria-label="Simulations">
          <h2 className="mb-3 font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-text-muted">
            Simulations
          </h2>
          <ul className="space-y-2 text-sm text-text-secondary">
            <li><Link href="/simulation/live" className={LINK_CLASS}>Live 2026/27 Twins</Link></li>
            <li><Link href="/simulation/historical" className={LINK_CLASS}>Historical Validation</Link></li>
            <li><Link href="/simulation/counterfactuals" className={LINK_CLASS}>Counterfactuals</Link></li>
            <li><Link href="/report" className={LINK_CLASS}>Master Report</Link></li>
          </ul>
        </nav>

        <nav aria-label="Causal research">
          <h2 className="mb-3 font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-text-muted">
            Causal Research
          </h2>
          <ul className="space-y-2 text-sm text-text-secondary">
            <li><Link href="/research/home-advantage" className={LINK_CLASS}>Home Advantage</Link></li>
            <li><Link href="/research/covid" className={LINK_CLASS}>COVID-19 Study</Link></li>
            <li><Link href="/research/rules" className={LINK_CLASS}>VAR &amp; 5 Subs</Link></li>
            <li><Link href="/research/referee" className={LINK_CLASS}>Referee Bias Lab</Link></li>
            <li><Link href="/research/promotion" className={LINK_CLASS}>Promotion Shock</Link></li>
            <li>
              <a
                href={docsHref}
                target="_blank"
                rel="noopener noreferrer"
                className="font-mono text-xs text-accent-emerald hover:underline"
              >
                OpenAPI /docs &#8599;
              </a>
            </li>
          </ul>
        </nav>
      </div>

      <div className="border-t border-border-subtle">
        <div className="mx-auto flex max-w-[1380px] flex-wrap items-center justify-between gap-2 px-5 py-4 font-mono text-[11px] text-text-muted md:px-8">
          <span>Verified read-only Parquet &amp; JSON artifacts</span>
          <span>Press Ctrl+K / &#8984;K anywhere for quick navigation</span>
        </div>
      </div>
    </footer>
  );
}
