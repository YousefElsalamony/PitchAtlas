"use client";

import { useMemo } from "react";
import { useTheme, type ThemeMode } from "@/components/ThemeProvider";

const MONO_FONT = '"IBM Plex Mono", ui-monospace, SFMono-Regular, Menlo, monospace';
const SANS_FONT = '"IBM Plex Sans", ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif';

export interface ChartTheme {
  mode: ThemeMode;
  isDark: boolean;
  colors: {
    emerald: string;
    amber: string;
    cyan: string;
    crimson: string;
    indigo: string;
    green: string;
    blue: string;
    gold: string;
    slate: string;
    emeraldSoft: string;
    roseSoft: string;
  };
  series: string[];
  text: string;
  textSecondary: string;
  muted: string;
  grid: string;
  border: string;
  surface: string;
  canvas: string;
  background: string;
  tooltip: {
    backgroundColor: string;
    borderColor: string;
    borderWidth: number;
    padding: [number, number];
    textStyle: {
      color: string;
      fontFamily: string;
      fontSize: number;
    };
    extraCssText: string;
  };
  axisLabel: {
    color: string;
    fontFamily: string;
    fontSize: number;
  };
  splitLine: {
    lineStyle: {
      color: string;
      type: "solid";
    };
  };
  legendText: {
    color: string;
    fontFamily: string;
    fontSize: number;
  };
  fontMono: string;
  fontSans: string;
}

export function buildChartTheme(mode: ThemeMode): ChartTheme {
  const isDark = mode !== "light";

  if (isDark) {
    return {
      mode: "dark",
      isDark: true,
      colors: {
        emerald: "#FFFFFF",
        amber: "#D9D9D9",
        cyan: "#B8B8B8",
        crimson: "#9A9A9A",
        indigo: "#E5E5E5",
        green: "#D9D9D9",
        blue: "#8C8C8C",
        gold: "#FFFFFF",
        slate: "#6B6B6B",
        emeraldSoft: "#333333",
        roseSoft: "#262626",
      },
      series: ["#FFFFFF", "#D9D9D9", "#9A9A9A", "#6B6B6B", "#E5E5E5", "#B3B3B3", "#808080", "#4D4D4D"],
      text: "#FFFFFF",
      textSecondary: "#D9D9D9",
      muted: "#9A9A9A",
      grid: "#333333",
      border: "#333333",
      surface: "#1A1A1A",
      canvas: "#0B0B0B",
      background: "#1A1A1A",
      tooltip: {
        backgroundColor: "#333333",
        borderColor: "#6B6B6B",
        borderWidth: 1,
        padding: [8, 12],
        textStyle: { color: "#FFFFFF", fontFamily: MONO_FONT, fontSize: 12 },
        extraCssText: "box-shadow: 0 10px 28px rgba(11,11,11,0.75); border-radius: 6px;",
      },
      axisLabel: { color: "#9A9A9A", fontFamily: MONO_FONT, fontSize: 11 },
      splitLine: { lineStyle: { color: "#262626", type: "solid" } },
      legendText: { color: "#D9D9D9", fontFamily: SANS_FONT, fontSize: 11 },
      fontMono: MONO_FONT,
      fontSans: SANS_FONT,
    };
  }

  return {
    mode: "light",
    isDark: false,
    colors: {
      emerald: "#0B0B0B",
      amber: "#333333",
      cyan: "#4D4D4D",
      crimson: "#6B6B6B",
      indigo: "#1A1A1A",
      green: "#333333",
      blue: "#595959",
      gold: "#0B0B0B",
      slate: "#6B6B6B",
      emeraldSoft: "#D9D9D9",
      roseSoft: "#E5E5E5",
    },
    series: ["#0B0B0B", "#333333", "#6B6B6B", "#1A1A1A", "#525252", "#8C8C8C", "#262626", "#A3A3A3"],
    text: "#0B0B0B",
    textSecondary: "#333333",
    muted: "#595959",
    grid: "#D9D9D9",
    border: "#D9D9D9",
    surface: "#FFFFFF",
    canvas: "#FFFFFF",
    background: "#FFFFFF",
    tooltip: {
      backgroundColor: "#0B0B0B",
      borderColor: "#333333",
      borderWidth: 1,
      padding: [8, 12],
      textStyle: { color: "#FFFFFF", fontFamily: MONO_FONT, fontSize: 12 },
      extraCssText: "box-shadow: 0 10px 28px rgba(11,11,11,0.16); border-radius: 6px;",
    },
    axisLabel: { color: "#6B6B6B", fontFamily: MONO_FONT, fontSize: 11 },
    splitLine: { lineStyle: { color: "#E5E5E5", type: "solid" } },
    legendText: { color: "#333333", fontFamily: SANS_FONT, fontSize: 11 },
    fontMono: MONO_FONT,
    fontSans: SANS_FONT,
  };
}

export function useChartTheme(): ChartTheme {
  const { theme } = useTheme();
  return useMemo(() => buildChartTheme(theme), [theme]);
}
