"use client";

import { useEffect, useMemo, useState } from "react";
import { buildUnifiedCountriesCollection, normalizeCountryName } from "@/lib/geoNormalize";
import type { Topology } from "topojson-specification";
import type { Feature, FeatureCollection, GeoJsonProperties, Geometry } from "geojson";
import type { LeagueGeo } from "@/lib/leagueGeo";
import type { LeagueMeta } from "./AtlasGlobe";
import { useChartTheme } from "@/lib/chartTheme";

export interface AtlasSvgFallbackProps {
  className?: string;
  leagues: LeagueGeo[];
  selectedLeague?: LeagueGeo;
  onSelectLeague?: (league: LeagueGeo) => void;
  liveCodes?: string[];
  leagueInfoByCode?: Record<string, LeagueMeta>;
  region?: "world" | "europe";
}

const SVG_WIDTH = 1000;
const SVG_HEIGHT = 460;
const LAT_MAX = 84;
const LAT_MIN = -56;

const COUNTRY_NAME_ALIASES: Record<string, string[]> = {
  England: ["United Kingdom"],
  Scotland: ["United Kingdom"],
  USA: ["United States of America", "United States"],
  Turkey: ["Turkey", "T\u00FCrkiye"],
};

function expandCountryNames(country: string): string[] {
  return COUNTRY_NAME_ALIASES[country] ?? [country];
}

function getFeatureName(feat: Feature<Geometry, GeoJsonProperties>): string {
  const props = feat.properties;
  if (props && typeof props === "object" && "name" in props) {
    const val = (props as { name?: unknown }).name;
    return typeof val === "string" ? normalizeCountryName(val, feat.id) : "";
  }
  return "";
}

function latLngToSvg(lat: number, lng: number): [number, number] {
  const x = (SVG_WIDTH * (lng + 180)) / 360;
  const y = (SVG_HEIGHT * (LAT_MAX - lat)) / (LAT_MAX - LAT_MIN);
  return [x, y];
}

function ringToPath(ring: number[][]): string {
  if (ring.length === 0) return "";
  const commands: string[] = [];
  let prevLng = ring[0][0];

  for (let i = 0; i < ring.length; i++) {
    const [lng, lat] = ring[i];
    const [x, y] = latLngToSvg(lat, lng);
    const cmd = i === 0 || Math.abs(lng - prevLng) > 180 ? "M" : "L";
    commands.push(`${cmd}${x.toFixed(1)},${y.toFixed(1)}`);
    prevLng = lng;
  }
  commands.push("Z");
  return commands.join(" ");
}

function geoJsonToPath(geometry: Geometry): string {
  if (geometry.type === "Polygon") {
    return geometry.coordinates.map(ringToPath).join(" ");
  }
  if (geometry.type === "MultiPolygon") {
    return geometry.coordinates
      .map((polygon) => polygon.map(ringToPath).join(" "))
      .join(" ");
  }
  return "";
}

const LONGITUDE_LINES = [-150, -120, -90, -60, -30, 0, 30, 60, 90, 120, 150];
const LATITUDE_LINES = [-30, 0, 30, 60];

export default function AtlasSvgFallback({
  className = "",
  leagues,
  selectedLeague,
  onSelectLeague,
  liveCodes = [],
  leagueInfoByCode = {},
  region = "world",
}: AtlasSvgFallbackProps) {
  const chartTheme = useChartTheme();
  const [countries, setCountries] = useState<Feature<Geometry, GeoJsonProperties>[]>([]);
  const [loadFailed, setLoadFailed] = useState(false);
  const [hoveredLeague, setHoveredLeague] = useState<LeagueGeo | null>(null);
  const [pointer, setPointer] = useState<{ x: number; y: number; w: number }>({
    x: 0,
    y: 0,
    w: 800,
  });

  useEffect(() => {
    let cancelled = false;

    const loadTopoJSON = async () => {
      try {
        const worldMod = await import("world-atlas/countries-110m.json");
        const topology = worldMod.default as unknown as Topology;
        const countriesGeo = buildUnifiedCountriesCollection(topology);

        if (!("features" in countriesGeo)) {
          throw new Error("Expected FeatureCollection from topojson feature()");
        }

        const fc = countriesGeo as FeatureCollection<Geometry, GeoJsonProperties>;
        const filtered = fc.features.filter((f) => String(f?.id ?? "") !== "010" && String(f?.properties?.name ?? "") !== "Antarctica").filter((f) => getFeatureName(f) !== "Antarctica");

        if (!cancelled) {
          setCountries(filtered);
        }
      } catch {
        if (!cancelled) {
          setLoadFailed(true);
        }
      }
    };

    void loadTopoJSON();

    return () => {
      cancelled = true;
    };
  }, []);

  const liveSet = useMemo(() => new Set(liveCodes), [liveCodes]);

  const { leagueCountries, liveCountries, selectedCountries } = useMemo(() => {
    const all = new Set<string>();
    const live = new Set<string>();
    const selected = new Set<string>();

    for (const l of leagues) {
      for (const name of expandCountryNames(l.country)) {
        all.add(name);
        if (liveSet.has(l.code)) live.add(name);
        if (selectedLeague?.code === l.code) selected.add(name);
      }
    }
    return { leagueCountries: all, liveCountries: live, selectedCountries: selected };
  }, [leagues, liveSet, selectedLeague]);

  const countryPaths = useMemo(
    () =>
      countries.map((feat, idx) => ({
        key: `${feat.id ?? idx}`,
        name: getFeatureName(feat),
        d: geoJsonToPath(feat.geometry),
      })),
    [countries]
  );

  const viewBox =
    region === "europe" ? "455 52 170 116" : `0 0 ${SVG_WIDTH} ${SVG_HEIGHT}`;
  const isZoomed = region === "europe";

  const hoveredMeta = hoveredLeague ? leagueInfoByCode[hoveredLeague.code] : undefined;
  const tooltipLeft =
    pointer.x > pointer.w - 220 ? Math.max(pointer.x - 196, 12) : pointer.x + 14;

  return (
    <div
      className={`relative h-[460px] w-full overflow-hidden bg-canvas md:h-[640px] ${className}`}
      onMouseMove={(e) => {
        const rect = e.currentTarget.getBoundingClientRect();
        setPointer({
          x: e.clientX - rect.left,
          y: e.clientY - rect.top,
          w: rect.width,
        });
      }}
    >
      {loadFailed ? (
        <div className="flex h-full items-center justify-center font-mono text-xs text-text-muted">
          Failed to load world map geometry.
        </div>
      ) : (
        <svg
          viewBox={viewBox}
          preserveAspectRatio="xMidYMid meet"
          className="h-full w-full select-none transition-all duration-500 ease-out"
          role="img"
          aria-label="Global football league atlas"
        >
          <rect x="0" y="0" width={SVG_WIDTH} height={SVG_HEIGHT} fill={chartTheme.canvas} />

          <g stroke={chartTheme.grid} strokeWidth={isZoomed ? 0.25 : 0.6} opacity={0.75}>
            {LONGITUDE_LINES.map((lng) => {
              const [x] = latLngToSvg(0, lng);
              return (
                <line key={`lng-${lng}`} x1={x} y1={0} x2={x} y2={SVG_HEIGHT} />
              );
            })}
            {LATITUDE_LINES.map((lat) => {
              const [, y] = latLngToSvg(lat, 0);
              return (
                <line
                  key={`lat-${lat}`}
                  x1={0}
                  y1={y}
                  x2={SVG_WIDTH}
                  y2={y}
                  stroke={lat === 0 ? chartTheme.border : chartTheme.grid}
                  strokeDasharray={lat === 0 ? "4 4" : undefined}
                />
              );
            })}
          </g>

          <g>
            {countryPaths.map(({ key, name, d }) => {
              const isSelected = selectedCountries.has(name);
              const isLive = liveCountries.has(name);
              const hasLeague = leagueCountries.has(name);

              const fill = isSelected
                ? chartTheme.colors.emerald
                : isLive
                  ? chartTheme.colors.emeraldSoft
                  : hasLeague
                    ? chartTheme.border
                    : chartTheme.surface;
              const stroke = isSelected
                ? chartTheme.colors.amber
                : isLive
                  ? chartTheme.colors.emerald
                  : hasLeague
                    ? chartTheme.muted
                    : chartTheme.grid;

              return (
                <path
                  key={key}
                  d={d}
                  fill={fill}
                  stroke={stroke}
                  strokeWidth={isZoomed ? (isSelected ? 0.4 : 0.22) : isSelected ? 1.1 : 0.55}
                  className="transition-colors duration-200"
                 vectorEffect="non-scaling-stroke"/>
              );
            })}
          </g>

          <g pointerEvents="none">
            {leagues.map((l) => {
              const isLive = liveSet.has(l.code);
              const isSelected = selectedLeague?.code === l.code;
              if (!isLive && !isSelected) return null;

              const [cx, cy] = latLngToSvg(l.lat, l.lng);
              const startR = isZoomed ? 1.6 : 4;
              const endR = isZoomed ? 6 : 16;
              const color = isSelected ? chartTheme.colors.amber : chartTheme.colors.emerald;

              return (
                <circle
                  key={`ring-${l.code}`}
                  cx={cx}
                  cy={cy}
                  r={startR}
                  fill="none"
                  stroke={color}
                  strokeWidth={isZoomed ? 0.45 : 1.2}
                >
                  <animate
                    attributeName="r"
                    from={startR}
                    to={endR}
                    dur="2.2s"
                    repeatCount="indefinite"
                  />
                  <animate
                    attributeName="opacity"
                    from="0.85"
                    to="0"
                    dur="2.2s"
                    repeatCount="indefinite"
                  />
                </circle>
              );
            })}
          </g>

          <g>
            {leagues.map((l) => {
              const [cx, cy] = latLngToSvg(l.lat, l.lng);
              const isLive = liveSet.has(l.code);
              const isSelected = selectedLeague?.code === l.code;
              const isHovered = hoveredLeague?.code === l.code;

              const baseR = isZoomed ? 1.3 : 3.2;
              const r = isSelected
                ? baseR * 1.55
                : isHovered
                  ? baseR * 1.4
                  : isLive
                    ? baseR * 1.25
                    : baseR;
              const fill = isSelected
                ? chartTheme.colors.amber
                : isLive
                  ? chartTheme.colors.emerald
                  : chartTheme.textSecondary;

              return (
                <circle
                  key={l.code}
                  cx={cx}
                  cy={cy}
                  r={r}
                  fill={fill}
                  stroke={chartTheme.canvas}
                  strokeWidth={isZoomed ? 0.35 : 0.9}
                  className="cursor-pointer transition-all duration-150"
                  onMouseEnter={() => setHoveredLeague(l)}
                  onMouseLeave={() => setHoveredLeague(null)}
                  onClick={() => onSelectLeague?.(l)}
                />
              );
            })}
          </g>
        </svg>
      )}

      {hoveredLeague && (
        <div
          className="pointer-events-none absolute z-20 rounded-lg border border-border-strong bg-surface px-3 py-2 shadow-[var(--shadow-lg)]"
          style={{
            left: tooltipLeft,
            top: Math.max(pointer.y - 12, 12),
          }}
        >
          <div className="flex items-center gap-2">
            <span className="text-xs font-bold text-text-primary">
              {hoveredMeta?.name ?? hoveredLeague.code}
            </span>
            {liveSet.has(hoveredLeague.code) && (
              <span className="rounded bg-accent-emerald-soft px-1.5 py-0.5 font-mono text-[9px] font-bold uppercase text-accent-emerald">
                Live
              </span>
            )}
          </div>
          <div className="mt-0.5 font-mono text-[10px] text-text-muted">
            {hoveredLeague.country} &middot; T{hoveredLeague.tier} &middot; {hoveredLeague.code}
          </div>
          {hoveredMeta?.title_favourite &&
            typeof hoveredMeta.title_favourite_prob === "number" && (
              <div className="mt-1 text-[11px] font-medium text-accent-emerald">
                Fav: {hoveredMeta.title_favourite} (
                {Math.round(hoveredMeta.title_favourite_prob * 100)}%)
              </div>
            )}
        </div>
      )}
    </div>
  );
}