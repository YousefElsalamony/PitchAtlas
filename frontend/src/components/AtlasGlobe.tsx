"use client";

import { useEffect, useRef, useState } from "react";
import { buildUnifiedCountriesCollection, normalizeCountryName } from "@/lib/geoNormalize";
import type { Topology } from "topojson-specification";
import type { Feature, FeatureCollection, GeoJsonProperties, Geometry } from "geojson";
import type { GlobeInstance } from "globe.gl";
import type { LeagueGeo } from "@/lib/leagueGeo";
import { useChartTheme } from "@/lib/chartTheme";

export interface LeagueMeta {
  league_code: string;
  name: string;
  country: string;
  tier: number;
  has_live_2026_27_twin?: boolean;
  title_favourite?: string | null;
  title_favourite_prob?: number | null;
}

export interface AtlasGlobeProps {
  leagues: LeagueGeo[];
  selectedLeague?: LeagueGeo;
  onSelectLeague?: (league: LeagueGeo) => void;
  liveCodes?: string[];
  leagueInfoByCode?: Record<string, LeagueMeta>;
  showAtmosphere?: boolean;
  onUnavailable?: () => void;
}

interface GlobePoint {
  code: string;
  name: string;
  country: string;
  tier: number;
  lat: number;
  lng: number;
  isLive: boolean;
  isSelected: boolean;
  titleFav: string | null;
  titleFavProb: number | null;
}

interface GlobeRing {
  code: string;
  lat: number;
  lng: number;
  isSelected: boolean;
}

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

function escapeHtml(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function isWebGLAvailable(): boolean {
  if (typeof window === "undefined") return false;
  try {
    const canvas = document.createElement("canvas");
    canvas.addEventListener(
      "webglcontextcreationerror",
      (event) => {
        event.preventDefault();
      },
      { once: true }
    );
    const gl =
      canvas.getContext("webgl2", { failIfMajorPerformanceCaveat: false }) ??
      canvas.getContext("webgl", { failIfMajorPerformanceCaveat: false });
    if (!gl) return false;
    if (typeof gl.isContextLost === "function" && gl.isContextLost()) {
      return false;
    }
    const loseExt = gl.getExtension("WEBGL_lose_context");
    loseExt?.loseContext();
    return true;
  } catch {
    return false;
  }
}

export default function AtlasGlobe({
  leagues,
  selectedLeague,
  onSelectLeague,
  liveCodes = [],
  leagueInfoByCode = {},
  showAtmosphere = true,
  onUnavailable,
}: AtlasGlobeProps) {
  const chartTheme = useChartTheme();
  const containerRef = useRef<HTMLDivElement>(null);
  const globeRef = useRef<GlobeInstance | null>(null);
  const polygonsRef = useRef<Feature<Geometry, GeoJsonProperties>[]>([]);
  const leaguesRef = useRef<LeagueGeo[]>(leagues);
  const onSelectRef = useRef<((league: LeagueGeo) => void) | undefined>(onSelectLeague);
  const onUnavailableRef = useRef<(() => void) | undefined>(onUnavailable);

  const [ready, setReady] = useState(false);

  useEffect(() => {
    leaguesRef.current = leagues;
    onSelectRef.current = onSelectLeague;
    onUnavailableRef.current = onUnavailable;
  }, [leagues, onSelectLeague, onUnavailable]);

  useEffect(() => {
    if (!isWebGLAvailable()) {
      onUnavailableRef.current?.();
      return;
    }

    const container = containerRef.current;
    if (!container) return;

    let cancelled = false;
    let instance: GlobeInstance | null = null;
    let resizeObserver: ResizeObserver | null = null;

    const init = async () => {
      try {
        const [globeMod, worldMod] = await Promise.all([
          import("globe.gl"),
          import("world-atlas/countries-110m.json"),
        ]);

        if (cancelled || !containerRef.current) return;

        const topology = worldMod.default as unknown as Topology;
        const countriesGeo = buildUnifiedCountriesCollection(topology);
        if (!("features" in countriesGeo)) {
          throw new Error("Expected FeatureCollection from topojson feature()");
        }

        const fc = countriesGeo as FeatureCollection<Geometry, GeoJsonProperties>;
        polygonsRef.current = fc.features.filter((f) => String(f?.id ?? "") !== "010" && String(f?.properties?.name ?? "") !== "Antarctica").filter(
          (f) => getFeatureName(f) !== "Antarctica"
        );

        const GlobeConstructor = (globeMod.default || globeMod) as new (
          element: HTMLElement
        ) => GlobeInstance;

        container.innerHTML = "";
        instance = new GlobeConstructor(container);
        globeRef.current = instance;

        const width = container.clientWidth || 800;
        const height = container.clientHeight || 600;

        instance
          .backgroundColor(chartTheme.canvas)
          .showAtmosphere(showAtmosphere)
          .atmosphereColor(chartTheme.colors.emerald)
          .showGraticules(true)
          .width(width)
          .height(height)
          .polygonsData(polygonsRef.current)
          .polygonStrokeColor(() => chartTheme.border)
          .polygonSideColor(() => chartTheme.surface)
          .polygonsTransitionDuration(250)
          .pointsMerge(false)
          .pointLat((d: object) => (d as GlobePoint).lat)
          .pointLng((d: object) => (d as GlobePoint).lng)
          .pointColor((d: object) => {
            const p = d as GlobePoint;
            if (p.isSelected) return chartTheme.colors.amber;
            return p.isLive ? chartTheme.colors.emerald : chartTheme.textSecondary;
          })
          .pointRadius((d: object) => {
            const p = d as GlobePoint;
            if (p.isSelected) return 0.85;
            return p.isLive ? 0.65 : 0.42;
          })
          .pointAltitude((d: object) => {
            const p = d as GlobePoint;
            if (p.isSelected) return 0.11;
            return p.isLive ? 0.07 : 0.04;
          })
          .pointLabel((d: object) => {
            const p = d as GlobePoint;
            const liveBadge = p.isLive
              ? `<span style="color:${chartTheme.colors.emerald};font-weight:700;margin-left:6px;">&#9679; LIVE</span>`
              : "";
            const favLine =
              p.titleFav && p.titleFavProb !== null
                ? `<div style="margin-top:4px;color:${chartTheme.colors.emerald};font-size:11px;">Fav: ${escapeHtml(p.titleFav)} (${Math.round(p.titleFavProb * 100)}%)</div>`
                : "";
            return `<div style="background:${chartTheme.canvas};border:1px solid ${chartTheme.border};border-radius:8px;padding:8px 10px;font-family:${chartTheme.fontSans};color:${chartTheme.text};min-width:160px;box-shadow:0 8px 24px rgba(0,0,0,0.35);">
              <div style="font-size:12px;font-weight:700;">${escapeHtml(p.name)}${liveBadge}</div>
              <div style="font-size:10px;color:${chartTheme.muted};margin-top:2px;">${escapeHtml(p.country)} &middot; T${p.tier} &middot; ${escapeHtml(p.code)}</div>
              ${favLine}
            </div>`;
          })
          .onPointClick((point: object) => {
            const p = point as GlobePoint;
            const match = leaguesRef.current.find((l) => l.code === p.code);
            if (match && onSelectRef.current) {
              onSelectRef.current(match);
            }
          })
          .ringLat((d: object) => (d as GlobeRing).lat)
          .ringLng((d: object) => (d as GlobeRing).lng)
          .ringColor((d: object) =>
            (d as GlobeRing).isSelected ? chartTheme.colors.amber : chartTheme.colors.emerald
          )
          .ringMaxRadius(3.2)
          .ringPropagationSpeed(1.4)
          .ringRepeatPeriod(1400);

        instance.pointOfView({ lat: 46, lng: 10, altitude: 2.1 }, 0);

        const controls = instance.controls();
        if (controls) {
          controls.autoRotate = true;
          controls.autoRotateSpeed = 0.35;
        }

        resizeObserver = new ResizeObserver((entries) => {
          if (cancelled || !globeRef.current) return;
          const entry = entries[0];
          if (!entry) return;
          const nextW = Math.round(entry.contentRect.width);
          const nextH = Math.round(entry.contentRect.height);
          if (nextW > 0 && nextH > 0) {
            globeRef.current.width(nextW).height(nextH);
          }
        });
        resizeObserver.observe(container);

        if (!cancelled) {
          setReady(true);
        }
      } catch {
        if (!cancelled) {
          onUnavailableRef.current?.();
        }
      }
    };

    void init();

    return () => {
      cancelled = true;
      resizeObserver?.disconnect();
      try {
        instance?._destructor?.();
      } catch {
        // Ignore teardown errors
      }
      globeRef.current = null;
      container.innerHTML = "";
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const instance = globeRef.current;
    if (!ready || !instance) return;

    const liveSet = new Set(liveCodes);
    const leagueCountries = new Set<string>();
    const liveCountries = new Set<string>();
    const selectedCountries = new Set<string>();

    for (const l of leagues) {
      for (const name of expandCountryNames(l.country)) {
        leagueCountries.add(name);
        if (liveSet.has(l.code)) liveCountries.add(name);
        if (selectedLeague?.code === l.code) selectedCountries.add(name);
      }
    }

    const points: GlobePoint[] = leagues.map((l) => {
      const meta = leagueInfoByCode[l.code];
      return {
        code: l.code,
        name: meta?.name ?? l.code,
        country: l.country,
        tier: l.tier,
        lat: l.lat,
        lng: l.lng,
        isLive: liveSet.has(l.code),
        isSelected: selectedLeague?.code === l.code,
        titleFav: meta?.title_favourite ?? null,
        titleFavProb:
          typeof meta?.title_favourite_prob === "number"
            ? meta.title_favourite_prob
            : null,
      };
    });

    const rings: GlobeRing[] = leagues
      .filter((l) => liveSet.has(l.code) || selectedLeague?.code === l.code)
      .map((l) => ({
        code: l.code,
        lat: l.lat,
        lng: l.lng,
        isSelected: selectedLeague?.code === l.code,
      }));

    instance
      .polygonCapColor((d: object) => {
        const name = getFeatureName(d as Feature<Geometry, GeoJsonProperties>);
        if (selectedCountries.has(name)) return chartTheme.colors.emerald;
        if (liveCountries.has(name)) return chartTheme.colors.emeraldSoft;
        if (leagueCountries.has(name)) return chartTheme.border;
        return chartTheme.surface;
      })
      .polygonAltitude((d: object) => {
        const name = getFeatureName(d as Feature<Geometry, GeoJsonProperties>);
        if (selectedCountries.has(name)) return 0.022;
        if (liveCountries.has(name)) return 0.017;
        if (leagueCountries.has(name)) return 0.012;
        return 0.006;
      })
      .pointsData(points)
      .ringsData(rings);
  }, [ready, leagues, liveCodes, selectedLeague, leagueInfoByCode, chartTheme]);

  useEffect(() => {
    const instance = globeRef.current;
    if (!ready || !instance) return;
    instance.showAtmosphere(showAtmosphere);
  }, [ready, showAtmosphere]);

  useEffect(() => {
    const instance = globeRef.current;
    if (!ready || !instance || !selectedLeague) return;

    const controls = instance.controls();
    if (controls) {
      controls.autoRotate = false;
    }

    instance.pointOfView(
      { lat: selectedLeague.lat, lng: selectedLeague.lng, altitude: 1.55 },
      1100
    );
  }, [ready, selectedLeague]);

  return (
    <div className="relative h-[460px] w-full overflow-hidden bg-canvas md:h-[640px]">
      {!ready && (
        <div className="absolute inset-0 z-10 flex items-center justify-center font-mono text-xs uppercase tracking-wider text-text-muted">
          Initializing 3D globe...
        </div>
      )}
      <div ref={containerRef} className="h-full w-full" />
    </div>
  );
}