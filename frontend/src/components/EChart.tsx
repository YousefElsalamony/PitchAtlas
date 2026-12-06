"use client";

import { useEffect, useRef } from "react";
import * as echarts from "echarts";
import { useChartTheme } from "@/lib/chartTheme";

export default function EChart({
  option,
  className = "h-64 w-full",
  ariaLabel = "Chart",
}: {
  option: echarts.EChartsCoreOption;
  className?: string;
  ariaLabel?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);
  const { mode } = useChartTheme();

  useEffect(() => {
    if (!ref.current) return;
    const chart = echarts.init(ref.current, undefined, { renderer: "canvas" });
    chartRef.current = chart;
    const ro = new ResizeObserver(() => chart.resize());
    ro.observe(ref.current);
    return () => {
      ro.disconnect();
      chart.dispose();
      chartRef.current = null;
    };
  }, []);

  useEffect(() => {
    chartRef.current?.setOption(option, { notMerge: true });
  }, [option, mode]);

  return <div ref={ref} role="img" aria-label={ariaLabel} className={className} />;
}
