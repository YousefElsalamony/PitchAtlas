"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { apiGet } from "@/lib/api";
import type { HealthResponse, LeakageGuardResponse, ManifestResponse } from "@/lib/types";
import {
  asBool,
  asNum,
  asRecord,
  asStr,
  fmtInt,
  fmtNum,
  fmtPct,
  fmtSci,
  fmtTimestamp,
  shortHash,
} from "@/lib/format";

interface AuditState {
  health: HealthResponse | null;
  manifest: ManifestResponse | null;
  leakage: LeakageGuardResponse | null;
}

export default function AuditDrawer() {
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [state, setState] = useState<AuditState>({
    health: null,
    manifest: null,
    leakage: null,
  });
  const panelRef = useRef<HTMLDivElement | null>(null);
  const closeRef = useRef<HTMLButtonElement | null>(null);
  const lastFocusedRef = useRef<HTMLElement | null>(null);

  const loadAudit = useCallback(async () => {
    setLoading(true);
    try {
      const [h, m, l] = await Promise.allSettled([
        apiGet<HealthResponse>("/health"),
        apiGet<ManifestResponse>("/manifest"),
        apiGet<LeakageGuardResponse>("/features/leakage"),
      ]);
      setState({
        health: h.status === "fulfilled" ? h.value : null,
        manifest: m.status === "fulfilled" ? m.value : null,
        leakage: l.status === "fulfilled" ? l.value : null,
      });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const onOpen = () => {
      setOpen(true);
      void loadAudit();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("pitchatlas:open-audit", onOpen);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("pitchatlas:open-audit", onOpen);
      window.removeEventListener("keydown", onKey);
    };
  }, [loadAudit]);

  useEffect(() => {
    if (!open) return;
    lastFocusedRef.current = document.activeElement as HTMLElement | null;
    const raf = window.requestAnimationFrame(() => closeRef.current?.focus());
    return () => {
      window.cancelAnimationFrame(raf);
      lastFocusedRef.current?.focus?.();
    };
  }, [open]);

  const copyHash = (key: string, val: string) => {
    navigator.clipboard?.writeText(val).catch(() => {});
    setCopiedKey(key);
    window.setTimeout(() => setCopiedKey(null), 1500);
  };

  const trapFocus = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== "Tab" || !panelRef.current) return;
    const focusables = Array.from(
      panelRef.current.querySelectorAll<HTMLElement>('button:not([disabled]), [href], [tabindex]:not([tabindex="-1"])')
    );
    if (focusables.length === 0) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (e.shiftKey) {
      if (document.activeElement === first || !panelRef.current.contains(document.activeElement)) {
        e.preventDefault();
        last.focus();
      }
    } else if (document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  };

  if (!open) return null;

  const { health, manifest, leakage } = state;
  const fingerprints = asRecord(manifest?.fingerprints);
  const temporal = asRecord(leakage?.temporal_guard);
  const selfRow = asRecord(leakage?.self_row_invariance);
  const future = asRecord(leakage?.future_perturbation);
  const forbidden = asRecord(leakage?.forbidden_feature_scan);
  const canary = asRecord(leakage?.target_shuffle_canary);
  const forbiddenHits = Array.isArray(forbidden?.hits) ? forbidden.hits.length : null;

  const guardChecks = [
    {
      name: "Temporal Ordering Guard",
      passed: asBool(temporal?.passed),
      detail: `Violations: home ${asNum(temporal?.home_last_after_or_equal_match) ?? "\u2014"} / away ${asNum(temporal?.away_last_after_or_equal_match) ?? "\u2014"} across ${fmtInt(asNum(temporal?.n_rows))} rows`,
    },
    {
      name: "Self-Row Invariance",
      passed: asBool(selfRow?.passed),
      detail: `Max abs diff on target row: ${fmtSci(asNum(selfRow?.self_row_max_abs_diff), 2)} (match ${asStr(selfRow?.match_id) ?? "\u2014"})`,
    },
    {
      name: "Future Perturbation Test",
      passed: asBool(future?.passed),
      detail: `Past-row drift: ${fmtSci(asNum(future?.past_rows_max_abs_diff), 2)} after perturbing ${fmtInt(asNum(future?.n_future_rows_perturbed))} rows >= ${asStr(future?.cutoff_date) ?? "\u2014"}`,
    },
    {
      name: "Forbidden Feature Scan",
      passed: asBool(forbidden?.passed),
      detail: `${fmtInt(asNum(forbidden?.n_checked))} features checked · ${forbiddenHits ?? "\u2014"} hits`,
    },
    {
      name: "Target-Shuffle Canary",
      passed: asBool(canary?.passed),
      detail: `Aligned RPS ${fmtNum(asNum(canary?.aligned_rps), 4)} vs Shuffled ${fmtNum(asNum(canary?.shuffled_rps), 4)} (Uniform ${fmtNum(asNum(canary?.uniform_rps), 4)})`,
    },
  ];

  const phases = manifest
    ? Object.entries(manifest.phases).sort((a, b) =>
        (a[1].completed_at ?? "").localeCompare(b[1].completed_at ?? "")
      )
    : [];

  const hashEntries: Array<{ key: string; label: string; value: string | null }> = [
    { key: "data", label: "Data Fingerprint", value: asStr(fingerprints?.data_fingerprint) },
    { key: "config", label: "Config Hash", value: asStr(fingerprints?.config_hash) },
    { key: "code", label: "Code Hash", value: asStr(fingerprints?.code_hash) },
  ];

  const alignedAcc = asNum(canary?.aligned_accuracy);
  const shuffledAcc = asNum(canary?.shuffled_accuracy);

  return (
    <div
      className="fixed inset-0 z-[9100] flex justify-end bg-scrim"
      onClick={(e) => {
        if (e.target === e.currentTarget) setOpen(false);
      }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="audit-drawer-title"
        onKeyDown={trapFocus}
        className="custom-scrollbar h-full w-full max-w-lg overflow-y-auto border-l border-border-subtle bg-surface p-5 text-text-primary shadow-[var(--shadow-lg)] sm:p-6"
      >
        <div className="mb-6 flex items-start justify-between gap-3 border-b border-border-subtle pb-4">
          <div>
            <div className="mb-1 flex items-center gap-2 font-mono text-[10px] uppercase tracking-widest text-accent-emerald">
              <span className="h-2 w-2 animate-pulse rounded-full bg-accent-emerald" aria-hidden="true" />
              Read-Only Audit Trail
            </div>
            <h2 id="audit-drawer-title" className="font-display text-2xl font-bold text-text-primary">
              Integrity &amp; Leakage Firewall
            </h2>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              onClick={() => void loadAudit()}
              disabled={loading}
              className="rounded-md border border-border-strong bg-elevated px-2.5 py-1 font-mono text-[10px] uppercase tracking-wider text-text-secondary transition-colors hover:border-accent-emerald hover:text-text-primary disabled:opacity-50"
            >
              {loading ? "..." : "Refresh"}
            </button>
            <button
              ref={closeRef}
              type="button"
              onClick={() => setOpen(false)}
              className="rounded-md border border-border-strong bg-elevated px-2.5 py-1 text-xs text-text-secondary transition-colors hover:border-accent-emerald hover:text-text-primary"
              aria-label="Close audit drawer"
            >
              &times;
            </button>
          </div>
        </div>

        <section className="mb-6 grid grid-cols-1 gap-2 sm:grid-cols-3" aria-label="Service status">
          <div className="rounded-xl border border-border-subtle bg-elevated p-3">
            <div className="font-mono text-[9px] uppercase tracking-wider text-text-muted">API Status</div>
            <div className="mt-1 text-sm font-bold uppercase text-accent-emerald">
              {health?.status ?? (loading ? "..." : "offline")}
            </div>
            <div className="font-mono text-[10px] text-text-muted">v{health?.version ?? "\u2014"}</div>
          </div>
          <div className="rounded-xl border border-border-subtle bg-elevated p-3">
            <div className="font-mono text-[9px] uppercase tracking-wider text-text-muted">Artifacts</div>
            <div className="num mt-1 text-lg font-bold text-text-primary">
              {fmtInt(manifest?.n_artifacts)}
            </div>
            <div className="font-mono text-[10px] text-text-muted">
              {fmtInt(asNum(fingerprints?.n_data_files))} workbooks
            </div>
          </div>
          <div className="rounded-xl border border-border-subtle bg-elevated p-3">
            <div className="font-mono text-[9px] uppercase tracking-wider text-text-muted">Firewall</div>
            <div
              className={`mt-1 text-sm font-bold ${
                leakage?.all_passed ? "text-accent-emerald" : "text-accent-gold"
              }`}
            >
              {leakage?.all_passed ? "5/5 PASS" : loading ? "..." : "CHECK"}
            </div>
            <div className="font-mono text-[10px] text-text-muted">
              {fmtInt(leakage?.n_features)} features
            </div>
          </div>
        </section>

        <section className="mb-6">
          <h3 className="mb-3 font-mono text-[10px] uppercase tracking-widest text-text-muted">
            Pre-Match Feature Firewall Checks
          </h3>
          <div className="space-y-2">
            {guardChecks.map((check) => (
              <div
                key={check.name}
                className="rounded-xl border border-border-subtle bg-elevated px-3.5 py-2.5"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-text-primary">{check.name}</span>
                  <span
                    className={`rounded px-1.5 py-0.5 font-mono text-[9px] font-bold uppercase ${
                      check.passed
                        ? "bg-accent-emerald-soft text-accent-emerald"
                        : check.passed === false
                          ? "bg-accent-rose-soft text-accent-rose"
                          : "bg-accent-gold-soft text-accent-gold"
                    }`}
                  >
                    {check.passed === true ? "Passed" : check.passed === false ? "Failed" : "..."}
                  </span>
                </div>
                <p className="mt-1 font-mono text-[10px] text-text-muted">{check.detail}</p>
              </div>
            ))}
          </div>

          {alignedAcc !== null && shuffledAcc !== null && (
            <div className="mt-3 rounded-xl border border-border-subtle bg-elevated p-3.5">
              <div className="mb-2 font-mono text-[10px] uppercase tracking-wider text-text-muted">
                Canary Accuracy Contrast
              </div>
              <div className="space-y-2 text-[11px]">
                <div>
                  <div className="mb-1 flex justify-between">
                    <span className="text-text-secondary">Aligned Targets</span>
                    <span className="num text-accent-emerald">{fmtPct(alignedAcc)}</span>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-subtle">
                    <div
                      className="h-full bg-accent-emerald"
                      style={{ width: `${Math.min(alignedAcc * 100, 100)}%` }}
                    />
                  </div>
                </div>
                <div>
                  <div className="mb-1 flex justify-between">
                    <span className="text-text-secondary">Shuffled Targets</span>
                    <span className="num text-accent-gold">{fmtPct(shuffledAcc)}</span>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-subtle">
                    <div
                      className="h-full bg-accent-gold"
                      style={{ width: `${Math.min(shuffledAcc * 100, 100)}%` }}
                    />
                  </div>
                </div>
              </div>
            </div>
          )}
        </section>

        <section className="mb-6">
          <div className="mb-3 flex items-center justify-between gap-2">
            <h3 className="font-mono text-[10px] uppercase tracking-widest text-text-muted">
              Pipeline Phases ({phases.length})
            </h3>
            <span className="font-mono text-[10px] text-text-muted">
              Updated {fmtTimestamp(manifest?.updated_at)}
            </span>
          </div>
          <div className="space-y-1.5">
            {phases.map(([name, phase]) => (
              <div
                key={name}
                className="flex items-center justify-between gap-2 rounded-lg border border-border-subtle bg-elevated px-3 py-2 text-[11px]"
              >
                <div className="flex min-w-0 items-center gap-2">
                  <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-accent-emerald" aria-hidden="true" />
                  <span className="truncate font-mono font-semibold uppercase tracking-wide text-text-primary">
                    {name}
                  </span>
                </div>
                <div className="flex shrink-0 items-center gap-3 font-mono text-[10px] text-text-muted">
                  <span>{shortHash(phase.signature, 8)}</span>
                  <span className="hidden sm:inline">{fmtTimestamp(phase.completed_at)}</span>
                </div>
              </div>
            ))}
          </div>
        </section>

        <section>
          <h3 className="mb-3 font-mono text-[10px] uppercase tracking-widest text-text-muted">
            SHA-256 Fingerprints
          </h3>
          <div className="space-y-2">
            {hashEntries.map((entry) => (
              <div
                key={entry.key}
                className="flex items-center justify-between gap-3 rounded-lg border border-border-subtle bg-subtle px-3 py-2"
              >
                <div className="min-w-0">
                  <div className="font-mono text-[9px] uppercase text-text-muted">{entry.label}</div>
                  <div className="truncate font-mono text-[10px] text-text-secondary">
                    {entry.value ?? "\u2014"}
                  </div>
                </div>
                {entry.value && (
                  <button
                    type="button"
                    onClick={() => copyHash(entry.key, entry.value!)}
                    className="shrink-0 rounded border border-border-strong bg-elevated px-2 py-1 font-mono text-[9px] uppercase text-text-secondary transition-colors hover:border-accent-emerald hover:text-accent-emerald"
                  >
                    {copiedKey === entry.key ? "Copied" : "Copy"}
                  </button>
                )}
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}
