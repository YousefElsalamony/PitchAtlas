import { fetchFirstJson } from "@/lib/extract";
import { asRecord, fmtInt } from "@/lib/format";
import { PageHero, StudioContainer } from "@/components/StudioUI";
import ReportReader, { type ReportFigure } from "@/components/ReportReader";

export const dynamic = "force-dynamic";

export default async function ReportPage() {
  const [reportRaw, figuresRaw] = await Promise.all([
    fetchFirstJson(["/report", "/report/markdown", "/report/summary"]),
    fetchFirstJson(["/report/figures", "/figures"]),
  ]);

  const rec = asRecord(reportRaw);
  const markdown =
    typeof reportRaw === "string"
      ? reportRaw
      : typeof rec?.markdown === "string"
        ? rec.markdown
        : typeof rec?.content === "string"
          ? rec.content
          : typeof rec?.body === "string"
            ? rec.body
            : "";

  const figList = Array.isArray(figuresRaw)
    ? figuresRaw
    : Array.isArray(asRecord(figuresRaw)?.figures)
      ? (asRecord(figuresRaw)?.figures as unknown[])
      : Array.isArray(rec?.figures)
        ? (rec.figures as unknown[])
        : [];

  const figures: ReportFigure[] = figList
    .map((item, idx) => {
      if (typeof item === "string") {
        const cleanName = item.split("/").pop() ?? `figure-${idx + 1}`;
        return {
          id: `fig-${idx}`,
          title: cleanName.replace(/\.png$/i, "").replace(/[_-]+/g, " "),
          url: item.startsWith("/") ? item : `/report/figures/${encodeURIComponent(item)}`,
        };
      }
      const f = asRecord(item);
      if (!f) return null;
      const url =
        typeof f.url === "string"
          ? f.url
          : typeof f.path === "string"
            ? f.path
            : typeof f.filename === "string"
              ? `/report/figures/${encodeURIComponent(f.filename)}`
              : null;
      if (!url) return null;
      return {
        id: String(f.id ?? `fig-${idx}`),
        title: String(f.title ?? f.name ?? `Figure ${idx + 1}`),
        caption: typeof f.caption === "string" ? f.caption : undefined,
        url,
      };
    })
    .filter((x): x is ReportFigure => x !== null);

  return (
    <main className="pb-16">
      <PageHero
        title="PitchAtlas Master Research Report"
        subtitle="Complete econometric methodology, rating calibration diagnostics, walk-forward evaluation, and empirical findings in a print-ready monograph."
        kpis={[
          { label: "Format", value: "72ch Editorial", sub: "Print & PDF ready" },
          { label: "Publication Figures", value: fmtInt(figures.length), sub: "Click to inspect" },
          { label: "Scope", value: "38 Leagues", sub: "1993 to 2026/27" },
          { label: "Data Policy", value: "Results Only", sub: "Leakage-audited" },
        ]}
      />

      <StudioContainer>
        <ReportReader markdown={markdown} figures={figures} />
      </StudioContainer>
    </main>
  );
}