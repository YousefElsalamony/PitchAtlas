"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import type { Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { apiUrl } from "@/lib/config";

export interface ReportFigure {
  id: string;
  title: string;
  caption?: string;
  url: string;
}

interface ParsedSection {
  id: string;
  heading: string;
  level: number;
  body: string;
}

const REMARK_PLUGINS = [remarkGfm];

const MD_COMPONENTS: Components = {
  p: ({ children }) => (
    <p className="text-[15px] leading-[1.75] text-text-secondary">{children}</p>
  ),
  strong: ({ children }) => (
    <strong className="font-semibold text-text-primary">{children}</strong>
  ),
  blockquote: ({ children }) => (
    <blockquote className="my-4 border-l-2 border-accent-emerald bg-subtle px-4 py-3 text-sm leading-relaxed text-text-secondary">
      {children}
    </blockquote>
  ),
  ul: ({ children }) => (
    <ul className="my-3 list-disc space-y-1.5 pl-5 text-[14.5px] leading-[1.7] text-text-secondary">
      {children}
    </ul>
  ),
  ol: ({ children }) => (
    <ol className="my-3 list-decimal space-y-1.5 pl-5 text-[14.5px] leading-[1.7] text-text-secondary">
      {children}
    </ol>
  ),
  li: ({ children }) => <li className="pl-0.5">{children}</li>,
  code: ({ className, children }) => {
    const isBlock = Boolean(className);
    if (isBlock) {
      return (
        <code className="custom-scrollbar block overflow-x-auto rounded-md border border-border-subtle bg-subtle p-3 font-mono text-xs text-text-primary">
          {children}
        </code>
      );
    }
    return (
      <code className="rounded border border-border-subtle bg-subtle px-1.5 py-0.5 font-mono text-[12px] text-text-primary">
        {children}
      </code>
    );
  },
  hr: () => <hr className="my-6 border-border-subtle" />,
  table: ({ children }) => (
    <div className="custom-scrollbar my-5 overflow-x-auto rounded-lg border border-border-subtle">
      <table className="studio-table min-w-[560px]">{children}</table>
    </div>
  ),
  a: ({ href, children }) => (
    <a
      href={href}
      className="font-medium text-accent-emerald underline underline-offset-2 hover:opacity-80"
    >
      {children}
    </a>
  ),
};

function splitMarkdownSections(md: string): ParsedSection[] {
  const lines = md.split(/\r?\n/);
  const sections: ParsedSection[] = [];
  const usedIds: Record<string, number> = {};

  let current: {
    id: string;
    heading: string;
    level: number;
    bodyLines: string[];
  } | null = null;
  let inFence = false;

  const makeId = (rawTitle: string, fallbackIdx: number) => {
    const base =
      rawTitle
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/(^-|-$)/g, "") || `section-${fallbackIdx}`;
    const count = usedIds[base] ?? 0;
    usedIds[base] = count + 1;
    return count === 0 ? base : `${base}-${count + 1}`;
  };

  for (const line of lines) {
    if (line.trim().startsWith("```")) {
      inFence = !inFence;
    }

    const headingMatch = !inFence
      ? /^(#{1,3})\s+(.+)$/.exec(line.trim())
      : null;
    if (headingMatch) {
      if (current) {
        sections.push({
          id: current.id,
          heading: current.heading,
          level: current.level,
          body: current.bodyLines.join("\n").trim(),
        });
      }
      const cleanTitle = headingMatch[2]
        .replace(/\*\*/g, "")
        .replace(/`/g, "")
        .trim();
      current = {
        id: makeId(cleanTitle, sections.length + 1),
        heading: cleanTitle,
        level: headingMatch[1].length,
        bodyLines: [],
      };
    } else if (!current) {
      if (line.trim() === "") continue;
      current = {
        id: makeId("overview", 1),
        heading: "Overview",
        level: 2,
        bodyLines: [line],
      };
    } else {
      current.bodyLines.push(line);
    }
  }

  if (current) {
    sections.push({
      id: current.id,
      heading: current.heading,
      level: current.level,
      body: current.bodyLines.join("\n").trim(),
    });
  }

  return sections;
}

export default function ReportReader({
  markdown,
  figures,
}: {
  markdown: string;
  figures: ReportFigure[];
}) {
  const sections = useMemo(() => splitMarkdownSections(markdown), [markdown]);
  const [lightbox, setLightbox] = useState<ReportFigure | null>(null);
  const lightboxPanelRef = useRef<HTMLDivElement | null>(null);
  const lightboxCloseRef = useRef<HTMLButtonElement | null>(null);
  const lastFocusedRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!lightbox) return;
    lastFocusedRef.current = document.activeElement as HTMLElement | null;
    const raf = window.requestAnimationFrame(() => lightboxCloseRef.current?.focus());
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setLightbox(null);
      if (e.key === "Tab" && lightboxPanelRef.current) {
        const focusables = Array.from(
          lightboxPanelRef.current.querySelectorAll<HTMLElement>('button:not([disabled]), [href]')
        );
        if (focusables.length === 0) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.cancelAnimationFrame(raf);
      window.removeEventListener("keydown", onKey);
      lastFocusedRef.current?.focus?.();
    };
  }, [lightbox]);

  return (
    <>
      <div className="grid gap-10 lg:grid-cols-[250px_1fr]">
        <aside className="hidden lg:block">
          <div className="custom-scrollbar sticky top-24 max-h-[calc(100vh-120px)] overflow-y-auto border-t-2 border-border-strong pr-2 pt-3">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-text-muted">
              Table of Contents
            </div>
            <nav className="mt-3 space-y-1.5" aria-label="Report sections">
              {sections.map((s) => (
                <a
                  key={s.id}
                  href={`#${s.id}`}
                  className={`block text-xs leading-snug text-text-secondary transition-colors hover:text-accent-emerald hover:underline ${
                    s.level >= 3
                      ? "pl-3 text-[11px] text-text-muted"
                      : "font-medium"
                  }`}
                >
                  {s.heading}
                </a>
              ))}
              {figures.length > 0 && (
                <a
                  href="#report-figures"
                  className="block pt-2 text-xs font-semibold text-accent-emerald hover:underline"
                >
                  Figures ({figures.length})
                </a>
              )}
            </nav>

            <div className="mt-6 border-t border-border-subtle pt-3">
              <button
                type="button"
                onClick={() => window.print()}
                className="w-full rounded-md border border-border-strong bg-surface px-3 py-1.5 text-xs font-semibold text-text-primary transition-colors hover:border-accent-emerald hover:text-accent-emerald"
              >
                Print / Save PDF
              </button>
            </div>
          </div>
        </aside>

        <article className="min-w-0 space-y-10">
          {sections.length > 0 && (
            <details className="studio-card p-4 lg:hidden">
              <summary className="cursor-pointer text-xs font-semibold uppercase tracking-wider text-text-muted">
                Jump to section
              </summary>
              <nav className="mt-3 grid gap-1.5" aria-label="Report sections mobile">
                {sections.map((s) => (
                  <a
                    key={s.id}
                    href={`#${s.id}`}
                    className={`block text-xs text-text-secondary hover:text-accent-emerald ${
                      s.level >= 3 ? "pl-3 text-[11px]" : "font-medium"
                    }`}
                  >
                    {s.heading}
                  </a>
                ))}
                {figures.length > 0 && (
                  <a href="#report-figures" className="block text-xs font-semibold text-accent-emerald">
                    Figures ({figures.length})
                  </a>
                )}
              </nav>
            </details>
          )}

          {sections.length > 0 ? (
            <div className="studio-card p-5 sm:p-6 md:p-10">
              <div className="mx-auto max-w-[74ch] space-y-8">
                {sections.map((s, idx) => (
                  <section
                    key={s.id}
                    id={s.id}
                    className="scroll-mt-28 space-y-3"
                  >
                    {s.level === 1 ? (
                      <h1 className="font-display text-2xl font-bold leading-tight text-text-primary md:text-3xl">
                        {s.heading}
                      </h1>
                    ) : s.level === 2 ? (
                      <h2
                        className={`${
                          idx > 0 ? "border-t border-border-subtle pt-6" : ""
                        } font-display text-xl font-bold text-text-primary`}
                      >
                        {s.heading}
                      </h2>
                    ) : (
                      <h3 className="pt-2 text-base font-bold text-text-primary">
                        {s.heading}
                      </h3>
                    )}

                    {s.body && (
                      <div className="space-y-3.5 text-[15px] leading-[1.75] text-text-secondary">
                        <ReactMarkdown components={MD_COMPONENTS} remarkPlugins={REMARK_PLUGINS}>
                          {s.body}
                        </ReactMarkdown>
                      </div>
                    )}
                  </section>
                ))}
              </div>
            </div>
          ) : (
            <div className="studio-card p-6 text-sm text-text-muted">
              Master report markdown was not returned by the API.
            </div>
          )}

          {figures.length > 0 && (
            <section
              id="report-figures"
              className="scroll-mt-28 border-t-2 border-border-strong pt-4"
            >
              <div className="mb-4">
                <h2 className="font-display text-xl font-bold text-text-primary">
                  Publication Figures ({figures.length})
                </h2>
                <p className="text-xs text-text-muted">
                  300 DPI publication graphics. Select any figure to inspect full resolution.
                </p>
              </div>

              <div className="grid gap-5 md:grid-cols-2">
                {figures.map((fig) => {
                  const src = fig.url.startsWith("http")
                    ? fig.url
                    : apiUrl(fig.url);
                  return (
                    <figure
                      key={fig.id}
                      className="studio-card overflow-hidden"
                    >
                      <button
                        type="button"
                        onClick={() => setLightbox({ ...fig, url: src })}
                        aria-label={`Open figure: ${fig.title}`}
                        className="block w-full bg-surface p-2 text-left transition-opacity hover:opacity-90"
                      >
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img
                          src={src}
                          alt={fig.title}
                          loading="lazy"
                          decoding="async"
                          className="h-60 w-full object-contain"
                        />
                      </button>
                      <figcaption className="border-t border-border-subtle bg-subtle px-4 py-2.5">
                        <div className="text-xs font-bold text-text-primary">
                          {fig.title}
                        </div>
                        {fig.caption && (
                          <div className="mt-0.5 text-[11px] text-text-muted">
                            {fig.caption}
                          </div>
                        )}
                      </figcaption>
                    </figure>
                  );
                })}
              </div>
            </section>
          )}
        </article>
      </div>

      {lightbox && (
        <div
          className="fixed inset-0 z-[9200] flex items-center justify-center bg-scrim p-4"
          onClick={(e) => {
            if (e.target === e.currentTarget) setLightbox(null);
          }}
        >
          <div
            ref={lightboxPanelRef}
            role="dialog"
            aria-modal="true"
            aria-label={lightbox.title}
            className="max-h-[92vh] w-full max-w-5xl overflow-auto rounded-xl border border-border-strong bg-surface p-4 shadow-[var(--shadow-lg)]"
          >
            <div className="mb-3 flex items-center justify-between gap-4 border-b border-border-subtle pb-2">
              <div className="text-sm font-bold text-text-primary">
                {lightbox.title}
              </div>
              <button
                ref={lightboxCloseRef}
                type="button"
                onClick={() => setLightbox(null)}
                className="shrink-0 rounded-md border border-border-strong bg-elevated px-2.5 py-1 text-xs font-semibold text-text-primary transition-colors hover:border-accent-emerald hover:text-accent-emerald"
              >
                Close (ESC)
              </button>
            </div>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={lightbox.url}
              alt={lightbox.title}
              className="max-h-[76vh] w-full rounded-md bg-surface object-contain"
            />
          </div>
        </div>
      )}
    </>
  );
}
