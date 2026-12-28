"use client";

import { useMemo, useState } from "react";
import type * as echarts from "echarts";
import ChartCard from "@/components/ChartCard";
import type { ChartTheme } from "@/lib/chartTheme";
import { useChartTheme } from "@/lib/chartTheme";
import { downloadCsv, downloadJson, fmtNum } from "@/lib/format";
import { ClubCrest, LeagueBadge, NationFlag } from "@/components/SportsBadges";

export interface DeskColumn {
  key: string;
  label: string;
  align?: "left" | "right";
  format?: "text" | "int" | "dec2" | "dec3" | "dec4" | "pct" | "signed3" | "signed4" | "pval";
  highlightSign?: boolean;
}

export interface BarChartSpec {
  title: string;
  subtitle?: string;
  exportName: string;
  labelKey: string;
  valueKey: string;
  ciLowKey?: string;
  ciHighKey?: string;
  xAxisName?: string;
  horizontal?: boolean;
  height?: number;
  limit?: number;
  sortByAbs?: boolean;
}

function formatCell(val: unknown, fmt: DeskColumn["format"]): string {
  if (val == null || val === "") return "-";
  if (typeof val === "boolean") return val ? "Yes" : "No";
  if (typeof val === "string" && (fmt === "text" || !fmt)) return val;
  const n = typeof val === "number" ? val : Number(val);
  if (!Number.isFinite(n)) return String(val);
  switch (fmt) {
    case "int":
      return Math.round(n).toLocaleString("en-US");
    case "dec2":
      return n.toFixed(2);
    case "dec3":
      return n.toFixed(3);
    case "dec4":
      return n.toFixed(4);
    case "pct": {
      const pct = Math.abs(n) <= 1.001 ? n * 100 : n;
      return `${pct.toFixed(1)}%`;
    }
    case "signed3":
      return `${n >= 0 ? "+" : ""}${n.toFixed(3)}`;
    case "signed4":
      return `${n >= 0 ? "+" : ""}${n.toFixed(4)}`;
    case "pval":
      return n < 0.0001 ? "<0.0001" : n.toFixed(4);
    default:
      return fmtNum(n, 3);
  }
}

function buildBarOption(
  spec: BarChartSpec,
  rows: Array<Record<string, unknown>>,
  theme: ChartTheme
): echarts.EChartsCoreOption | null {
  const valid = rows
    .filter((r) => Number.isFinite(Number(r[spec.valueKey])))
    .map((r) => ({
      label: String(r[spec.labelKey] ?? ""),
      val: Number(r[spec.valueKey]),
      low: spec.ciLowKey != null ? Number(r[spec.ciLowKey]) : NaN,
      high: spec.ciHighKey != null ? Number(r[spec.ciHighKey]) : NaN,
    }));

  if (valid.length === 0) return null;

  const ordered = spec.sortByAbs
    ? [...valid].sort((a, b) => Math.abs(b.val) - Math.abs(a.val))
    : valid;
  const sliced = spec.limit ? ordered.slice(0, spec.limit) : ordered;

  if (spec.horizontal) {
    return {
      grid: { top: 18, right: 36, bottom: 38, left: 145 },
      tooltip: {
        ...theme.tooltip,
        trigger: "axis",
        axisPointer: { type: "shadow" },
      },
      xAxis: {
        type: "value",
        name: spec.xAxisName ?? "",
        nameLocation: "middle",
        nameGap: 24,
        nameTextStyle: theme.axisLabel,
        axisLabel: theme.axisLabel,
        splitLine: theme.splitLine,
      },
      yAxis: {
        type: "category",
        inverse: true,
        data: sliced.map((d) => d.label),
        axisLabel: { ...theme.axisLabel, fontSize: 10 },
      },
      series: [
        {
          type: "bar",
          barWidth: 12,
          data: sliced.map((d) => ({
            value: Number(d.val.toFixed(4)),
            itemStyle: { color: d.val < 0 ? theme.colors.crimson : theme.colors.emerald },
          })),
        },
      ],
    };
  }

  return {
    grid: { top: 20, right: 20, bottom: 48, left: 56 },
    tooltip: {
      ...theme.tooltip,
      trigger: "axis",
    },
    xAxis: {
      type: "category",
      data: sliced.map((d) => d.label),
      axisLabel: { ...theme.axisLabel, rotate: sliced.length > 10 ? 35 : 0, fontSize: 10 },
    },
    yAxis: {
      type: "value",
      name: spec.xAxisName ?? "",
      nameTextStyle: theme.axisLabel,
      axisLabel: theme.axisLabel,
      splitLine: theme.splitLine,
    },
    series: [
      {
        type: "bar",
        barMaxWidth: 22,
        data: sliced.map((d) => ({
          value: Number(d.val.toFixed(4)),
          itemStyle: { color: d.val < 0 ? theme.colors.crimson : theme.colors.emerald },
        })),
      },
    ],
  };
}


const CLUB_COLS = new Set(["team", "club", "club_name", "home_team", "away_team", "focal_team", "focus_team", "winner", "runner_up"]);
const LEAGUE_COLS = new Set(["league_code", "primary_league", "league"]);
const NATION_COLS = new Set(["nation", "country", "referee_country"]);

function renderEntityCell(colKey: string, raw: unknown, formatted: string) {
  if (formatted === "-" || typeof raw !== "string" || !raw.trim()) return formatted;
  const val = raw.trim();
  const ck = colKey.toLowerCase();
  if (LEAGUE_COLS.has(ck) && /^[A-Za-z0-9]{2,5}$/.test(val)) {
    return <LeagueBadge code={val.toUpperCase()} compact />;
  }
  if (CLUB_COLS.has(ck)) {
    return (
      <span className="inline-flex items-center gap-2">
        <ClubCrest name={val} size={17} />
        <span>{formatted}</span>
      </span>
    );
  }
  if (NATION_COLS.has(ck)) {
    return (
      <span className="inline-flex items-center gap-2">
        <NationFlag name={val} size={16} />
        <span>{formatted}</span>
      </span>
    );
  }
  return formatted;
}

export default function DataTableChartDesk({
  tableTitle,
  tableSubtitle,
  exportName,
  rows,
  columns,
  chart,
  secondaryChart,
  searchable = true,
}: {
  tableTitle: string;
  tableSubtitle?: string;
  exportName: string;
  rows: Array<Record<string, unknown>>;
  columns: DeskColumn[];
  chart?: BarChartSpec;
  secondaryChart?: BarChartSpec;
  searchable?: boolean;
}) {
  const [query, setQuery] = useState("");
  const [sortKey, setSortKey] = useState<string | null>(null);
  const [sortAsc, setSortAsc] = useState(false);
  const chartTheme = useChartTheme();

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = q
      ? rows.filter((r) =>
          columns.some((c) => String(r[c.key] ?? "").toLowerCase().includes(q))
        )
      : [...rows];

    if (sortKey) {
      list.sort((a, b) => {
        const av = a[sortKey];
        const bv = b[sortKey];
        const an = Number(av);
        const bn = Number(bv);
        if (Number.isFinite(an) && Number.isFinite(bn)) {
          return sortAsc ? an - bn : bn - an;
        }
        return sortAsc
          ? String(av ?? "").localeCompare(String(bv ?? ""))
          : String(bv ?? "").localeCompare(String(av ?? ""));
      });
    }
    return list;
  }, [rows, columns, query, sortKey, sortAsc]);

  const opt1 = useMemo(
    () => (chart ? buildBarOption(chart, rows, chartTheme) : null),
    [chart, rows, chartTheme]
  );
  const opt2 = useMemo(
    () => (secondaryChart ? buildBarOption(secondaryChart, rows, chartTheme) : null),
    [secondaryChart, rows, chartTheme]
  );

  const toggleSort = (key: string) => {
    if (sortKey === key) setSortAsc((a) => !a);
    else {
      setSortKey(key);
      setSortAsc(false);
    }
  };

  return (
    <div className="space-y-6">
      {(opt1 || opt2) && (
        <div className={`grid gap-6 ${opt1 && opt2 ? "lg:grid-cols-2" : ""}`}>
          {opt1 && chart && (
            <ChartCard
              title={chart.title}
              subtitle={chart.subtitle}
              option={opt1}
              height={chart.height ?? 360}
              exportName={chart.exportName}
            />
          )}
          {opt2 && secondaryChart && (
            <ChartCard
              title={secondaryChart.title}
              subtitle={secondaryChart.subtitle}
              option={opt2}
              height={secondaryChart.height ?? 360}
              exportName={secondaryChart.exportName}
            />
          )}
        </div>
      )}

      <section className="studio-card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle px-4 py-3">
          <div>
            <h2 className="text-sm font-bold text-text-primary">{tableTitle}</h2>
            {tableSubtitle && <p className="text-xs text-text-muted">{tableSubtitle}</p>}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {searchable && rows.length > 6 && (
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Filter rows..."
                aria-label={`Filter ${tableTitle}`}
                className="rounded-md border border-border-strong bg-surface px-2.5 py-1 text-xs text-text-primary placeholder:text-text-muted focus:border-accent-emerald"
              />
            )}
            <button
              type="button"
              onClick={() => downloadCsv(exportName, filtered)}
              title={`Download ${tableTitle} as CSV`}
              className="rounded-md border border-border-strong bg-surface px-2 py-1 font-mono text-[10px] font-semibold uppercase tracking-wide text-text-secondary transition-colors hover:border-accent-emerald hover:text-accent-emerald"
            >
              CSV
            </button>
            <button
              type="button"
              onClick={() => downloadJson(exportName, filtered)}
              title={`Download ${tableTitle} as JSON`}
              className="rounded-md border border-border-strong bg-surface px-2 py-1 font-mono text-[10px] font-semibold uppercase tracking-wide text-text-secondary transition-colors hover:border-accent-emerald hover:text-accent-emerald"
            >
              JSON
            </button>
          </div>
        </div>

        {filtered.length === 0 ? (
          <div className="p-6 text-xs text-text-muted">
            No rows available for this view. Verify that the FastAPI backend is running and artifacts are generated.
          </div>
        ) : (
          <div className="custom-scrollbar overflow-x-auto">
            <table className={`studio-table ${columns.length > 5 ? "min-w-[720px]" : "min-w-[420px]"}`}>
              <thead>
                <tr>
                  {columns.map((col, colIdx) => (
                    <th
                      key={col.key}
                      scope="col"
                      aria-sort={
                        sortKey === col.key ? (sortAsc ? "ascending" : "descending") : "none"
                      }
                      className={`${col.align === "right" ? "text-right" : "text-left"} ${
                        colIdx === 0 ? "sticky-col" : ""
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => toggleSort(col.key)}
                        className="inline-flex items-center gap-1 transition-colors hover:text-text-primary"
                      >
                        <span>{col.label}</span>
                        {sortKey === col.key && (
                          <span aria-hidden="true">{sortAsc ? "\u25B2" : "\u25BC"}</span>
                        )}
                      </button>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {filtered.map((row, idx) => (
                  <tr key={idx}>
                    {columns.map((col, colIdx) => {
                      const raw = row[col.key];
                      const num = Number(raw);
                      const colorCls =
                        col.highlightSign && Number.isFinite(num)
                          ? num < 0
                            ? "font-semibold text-accent-rose"
                            : num > 0
                              ? "font-semibold text-accent-emerald"
                              : "text-text-secondary"
                          : col.align === "right"
                            ? "text-text-primary"
                            : colIdx === 0
                              ? "font-medium text-text-primary"
                              : "";
                      return (
                        <td
                          key={col.key}
                          className={`${col.align === "right" ? "num text-right" : "text-left"} ${
                            colIdx === 0 ? "sticky-col" : ""
                          } ${colorCls}`}
                        >
                          {renderEntityCell(col.key, raw, formatCell(raw, col.format))}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
