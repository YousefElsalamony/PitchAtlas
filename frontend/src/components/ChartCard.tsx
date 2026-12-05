"use client";

import { useEffect, useRef } from "react";
import * as echarts from "echarts";
import type { ReactNode } from "react";
import { useChartTheme } from "@/lib/chartTheme";

export { useChartTheme } from "@/lib/chartTheme";

export default function ChartCard({
  title,
  subtitle,
  eyebrow,
  option,
  height = 360,
  controls,
  footer,
  exportName,
  onChartClick,
}: {
  title: string;
  subtitle?: string;
  eyebrow?: string;
  option: echarts.EChartsCoreOption;
  height?: number;
  controls?: ReactNode;
  footer?: ReactNode;
  exportName?: string;
  onChartClick?: (params: unknown) => void;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const instanceRef = useRef<echarts.ECharts | null>(null);
  const chartTheme = useChartTheme();

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const chart = echarts.init(el, undefined, { renderer: "canvas" });
    instanceRef.current = chart;

    const observer = new ResizeObserver(() => {
      chart.resize();
    });
    observer.observe(el);

    return () => {
      observer.disconnect();
      chart.dispose();
      instanceRef.current = null;
    };
  }, []);

  useEffect(() => {
    const chart = instanceRef.current;
    if (!chart) return;
    chart.setOption(option, { notMerge: true });
  }, [option, chartTheme.mode]);

  useEffect(() => {
    const chart = instanceRef.current;
    if (!chart || !onChartClick) return;
    const handler = (params: unknown) => onChartClick(params);
    chart.on("click", handler);
    return () => {
      chart.off("click", handler);
    };
  }, [onChartClick]);

  const handleDownloadPng = () => {
    const chart = instanceRef.current;
    if (!chart) return;
    const url = chart.getDataURL({
      type: "png",
      pixelRatio: 2,
      backgroundColor: chartTheme.background,
    });
    const a = document.createElement("a");
    a.href = url;
    a.download = `${exportName ?? "pitchatlas-chart"}.png`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  };

  return (
    <div className="studio-card overflow-hidden">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-border-subtle px-4 py-3">
        <div className="min-w-0">
          {eyebrow && (
            <p className="mb-0.5 font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-accent-emerald">
              {eyebrow}
            </p>
          )}
          <h3 className="text-sm font-bold text-text-primary">{title}</h3>
          {subtitle && <p className="mt-0.5 text-xs text-text-muted">{subtitle}</p>}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {controls}
          <button
            type="button"
            onClick={handleDownloadPng}
            title="Download chart as PNG"
            aria-label={`Download ${title} as PNG`}
            className="rounded-md border border-border-strong bg-surface px-2 py-1 font-mono text-[10px] font-semibold uppercase tracking-wide text-text-secondary transition-colors hover:border-accent-emerald hover:text-accent-emerald"
          >
            PNG
          </button>
        </div>
      </div>

      <div className="p-3">
        <div
          ref={containerRef}
          role="img"
          aria-label={title}
          style={{ height: `${height}px`, width: "100%" }}
        />
      </div>

      {footer && (
        <div className="border-t border-border-subtle bg-subtle px-4 py-2 text-xs text-text-muted">
          {footer}
        </div>
      )}
    </div>
  );
}
