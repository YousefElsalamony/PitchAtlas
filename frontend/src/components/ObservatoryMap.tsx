"use client";
/* eslint-disable @next/next/no-img-element */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import type * as LeafletNS from "leaflet";
import "leaflet/dist/leaflet.css";
import { buildUnifiedCountriesCollection, normalizeCountryName } from "@/lib/geoNormalize";
import worldAtlas50m from "world-atlas/countries-50m.json";
import { apiGet } from "@/lib/api";
import { useChartTheme } from "@/lib/chartTheme";
import { getFlagUrl, LEAGUE_COORDS, toAtlasCountryName } from "@/lib/atlasData";
import { ClubCrest, LeagueBadge, resolveLeagueBadgeUrl } from "@/components/SportsBadges";
import { fmtDate, fmtGoals, fmtInt, fmtNum, fmtPct } from "@/lib/format";
import type { LeagueHfaRow, LeagueInfo, LiveTableRow } from "@/lib/types";

type BasemapId = "atlas" | "clean" | "dark" | "terrain" | "satellite";
type OverlayMode = "status" | "hfa" | "depth" | "clean";
type RegionPreset = "world" | "europe" | "mena" | "americas" | "asia";

interface MenaStandingRow {
  team: string;
  played: number;
  w: number;
  d: number;
  l: number;
  gf: number;
  ga: number;
  gd: number;
  pts: number;
}

interface MenaRecentMatch {
  date: string;
  home: string;
  away: string;
  hg: number;
  ag: number;
}

interface LeagueDossier {
  league_code: string;
  latest_season: string;
  as_of_date: string;
  season_matches: number;
  historical_matches: number;
  historical_start: string;
  historical_end: string;
  historical_seasons: number;
  table: MenaStandingRow[];
  historical_elo_top: MenaHistElo[];
  recent: MenaRecentMatch[];
}

interface MenaHistElo {
  team: string;
  elo: number;
  matches: number;
}

interface MenaLeagueLive {
  league_code: string;
  name: string;
  country: string;
  continent: string;
  as_of_date: string;
  n_matches: number;
  home_win_pct: number;
  draw_pct: number;
  away_win_pct: number;
  avg_home_goals: number;
  avg_away_goals: number;
  hfa_goals: number;
  leader: string;
  table: MenaStandingRow[];
  recent: MenaRecentMatch[];
  historical_matches?: number;
  historical_start?: string;
  historical_seasons?: number;
  historical_elo_top?: MenaHistElo[];
}

const PRESETS: Record<
  RegionPreset,
  { label: string; center: [number, number]; zoom: number }
> = {
  world: { label: "Global", center: [24, 14], zoom: 2 },
  europe: { label: "Europe", center: [49.5, 10.5], zoom: 5 },
  mena: { label: "MENA", center: [27.2, 38.2], zoom: 5 },
  americas: { label: "Americas", center: [-6, -66], zoom: 3 },
  asia: { label: "East Asia", center: [34, 126], zoom: 4 },
};

/**
 * Eliminates the classic GIS antimeridian horizontal streak across Russia (Chukotka) & Fiji.
 * Continuously unwraps any polygon ring crossing ±180° so vertices never jump 360° across the map,
 * centers the ring's median longitude back into [-180, 180], and drops polar Antarctica wrap bands.
 */
function unwrapRing(ring: number[][]): number[][] | null {
  if (!ring || ring.length < 4) return null;
  const out: number[][] = [[ring[0][0], ring[0][1]]];
  let offset = 0;
  for (let i = 1; i < ring.length; i++) {
    const prevRaw = ring[i - 1][0];
    const currRaw = ring[i][0];
    const diff = currRaw - prevRaw;
    if (diff > 180) offset -= 360;
    else if (diff < -180) offset += 360;
    out.push([currRaw + offset, ring[i][1]]);
  }
  // If ring did not close in longitude (e.g. polar wrap), reject degenerate streak
  if (Math.abs(out[0][0] - out[out.length - 1][0]) > 25) return null;

  const lons = out.map((p) => p[0]).sort((a, b) => a - b);
  const med = lons[Math.floor(lons.length / 2)] ?? 0;
  let shift = 0;
  if (med < -180) shift = 360;
  else if (med > 180) shift = -360;
  if (shift !== 0) {
    for (let i = 0; i < out.length; i++) out[i][0] += shift;
  }
  return out;
}

function sanitizeAntimeridian(fc: GeoJSON.FeatureCollection): GeoJSON.FeatureCollection {
  const cleanFeatures: GeoJSON.Feature[] = [];
  for (const feat of fc.features.filter((f) => String(f?.id ?? "") !== "010" && String(f?.properties?.name ?? "") !== "Antarctica")) {
    const name = String(normalizeCountryName(feat.properties?.name, feat.id) ?? "");
    if (name === "Antarctica") continue;
    const geom = feat.geometry;
    if (!geom) continue;
    if (geom.type === "Polygon") {
      const rings = geom.coordinates
        .map((r) => unwrapRing(r as number[][]))
        .filter((r): r is number[][] => r !== null);
      if (rings.length > 0) {
        cleanFeatures.push({
          ...feat,
          geometry: { type: "Polygon", coordinates: rings },
        });
      }
    } else if (geom.type === "MultiPolygon") {
      const polys: number[][][][] = [];
      for (const poly of geom.coordinates) {
        const rings = poly
          .map((r) => unwrapRing(r as number[][]))
          .filter((r): r is number[][] => r !== null);
        if (rings.length > 0) polys.push(rings);
      }
      if (polys.length > 0) {
        cleanFeatures.push({
          ...feat,
          geometry: { type: "MultiPolygon", coordinates: polys },
        });
      }
    } else {
      cleanFeatures.push(feat);
    }
  }
  return { type: "FeatureCollection", features: cleanFeatures };
}

export default function ObservatoryMap({
  leagues,
  hfaRows,
}: {
  leagues: LeagueInfo[];
  hfaRows: LeagueHfaRow[];
}) {
  const chartTheme = useChartTheme();
  const [basemap, setBasemap] = useState<BasemapId>("atlas");
  const [overlayMode, setOverlayMode] = useState<OverlayMode>("status");
  const [region, setRegion] = useState<RegionPreset>("world");
  const [filterMode, setFilterMode] = useState<"all" | "live" | "tier1" | "mena">("all");
  const [search, setSearch] = useState("");
  const [directoryOpenMobile, setDirectoryOpenMobile] = useState(false);
  const [zoomReadout, setZoomReadout] = useState<number>(2);
  const [mapReady, setMapReady] = useState(false);
  const [menaData, setMenaData] = useState<Record<string, MenaLeagueLive>>({});
  const [dossiers, setDossiers] = useState<Record<string, LeagueDossier>>({});
  const [tableTab, setTableTab] = useState<"standings" | "forecast">("standings");
  const [showFullTable, setShowFullTable] = useState(false);

  useEffect(() => {
    let cancelled = false;
    fetch("/data/mena_live_2026_27.json")
      .then((r) => (r.ok ? r.json() : {}))
      .then((j: Record<string, MenaLeagueLive>) => {
        if (!cancelled && j && typeof j === "object") setMenaData(j);
      })
      .catch(() => {});
    fetch("/data/all_league_dossiers.json")
      .then((r) => (r.ok ? r.json() : {}))
      .then((j: Record<string, LeagueDossier>) => {
        if (!cancelled && j && typeof j === "object") setDossiers(j);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  const allLeagues = useMemo<LeagueInfo[]>(() => {
    const existingCodes = new Set(leagues.map((l) => l.league_code));
    const extras: LeagueInfo[] = [];
    for (const code of ["EGY", "SAU"]) {
      if (existingCodes.has(code)) continue;
      const md = menaData[code];
      if (!md) continue;
      extras.push({
        league_code: code,
        name: md.name,
        country: md.country,
        continent: md.continent,
        tier: 1,
        source: "RSSSF (1948/1976) + LiveScore/365Scores 2026/27",
        format: "Round-robin",
        has_live_2026_27_twin: true,
        live_as_of_date: md.as_of_date,
        title_favourite: md.leader,
        title_favourite_prob: null,
      });
    }
    return [...extras, ...leagues];
  }, [leagues, menaData]);

  const allHfaRows = useMemo<LeagueHfaRow[]>(() => {
    const existingCodes = new Set(hfaRows.map((r) => r.league_code));
    const extras: LeagueHfaRow[] = [];
    for (const code of ["EGY", "SAU"]) {
      if (existingCodes.has(code)) continue;
      const md = menaData[code];
      if (!md) continue;
      extras.push({
        league_code: code,
        country: md.country,
        continent: md.continent,
        latest_season: "2026/27",
        season_start_year: 2026,
        n_matches: md.n_matches,
        home_win_pct_latest: md.home_win_pct,
        draw_pct_latest: md.draw_pct,
        away_win_pct_latest: md.away_win_pct,
        avg_home_goals: md.avg_home_goals,
        avg_away_goals: md.avg_away_goals,
        avg_goal_diff_latest: md.hfa_goals,
        hfa_goals_latest: md.hfa_goals,
        hfa_elo_latest: md.hfa_goals * 165,
      });
    }
    return [...extras, ...hfaRows];
  }, [hfaRows, menaData]);

  const [selectedCode, setSelectedCode] = useState<string>(
    () =>
      leagues.find((l) => l.league_code === "E0")?.league_code ??
      leagues.find((l) => l.has_live_2026_27_twin)?.league_code ??
      leagues[0]?.league_code ??
      "E0"
  );

  const [hoveredInfo, setHoveredInfo] = useState<{
    code?: string;
    iso2?: string;
    title: string;
    detail: string;
    sub?: string;
  } | null>(null);

  const [liveTable, setLiveTable] = useState<LiveTableRow[] | null>(null);
  const [loadingTable, setLoadingTable] = useState(false);

  const mapContainerRef = useRef<HTMLDivElement>(null);
  const leafletRef = useRef<typeof LeafletNS | null>(null);
  const mapRef = useRef<LeafletNS.Map | null>(null);
  const baseLayerRef = useRef<LeafletNS.TileLayer | null>(null);
  const labelLayerRef = useRef<LeafletNS.TileLayer | null>(null);
  const geoLayerRef = useRef<LeafletNS.GeoJSON | null>(null);
  const markersLayerRef = useRef<LeafletNS.LayerGroup | null>(null);

  const liveCount = useMemo(
    () => allLeagues.filter((l) => l.has_live_2026_27_twin).length,
    [allLeagues]
  );
  const archiveCount = Math.max(0, allLeagues.length - liveCount);

  const hfaByCode = useMemo(() => {
    const m: Record<string, LeagueHfaRow> = {};
    for (const r of allHfaRows) m[r.league_code] = r;
    return m;
  }, [allHfaRows]);

  const { countryStats, minHfa, maxHfa } = useMemo(() => {
    const map: Record<
      string,
      { leagues: LeagueInfo[]; hasLive: boolean; hfaSum: number; hfaCount: number }
    > = {};
    let minH = Infinity;
    let maxH = -Infinity;

    for (const lg of allLeagues) {
      const atlasName = toAtlasCountryName(lg.country);
      const entry = map[atlasName] ?? {
        leagues: [],
        hasLive: false,
        hfaSum: 0,
        hfaCount: 0,
      };
      entry.leagues.push(lg);
      if (lg.has_live_2026_27_twin) entry.hasLive = true;
      const h = hfaByCode[lg.league_code];
      if (h && Number.isFinite(h.hfa_goals_latest)) {
        entry.hfaSum += h.hfa_goals_latest;
        entry.hfaCount += 1;
        minH = Math.min(minH, h.hfa_goals_latest);
        maxH = Math.max(maxH, h.hfa_goals_latest);
      }
      map[atlasName] = entry;
    }

    return {
      countryStats: map,
      minHfa: Number.isFinite(minH) ? minH : 0.2,
      maxHfa: Number.isFinite(maxH) ? maxH : 0.55,
    };
  }, [allLeagues, hfaByCode]);

  const selectedLeague = useMemo(
    () => allLeagues.find((l) => l.league_code === selectedCode) ?? allLeagues[0] ?? null,
    [allLeagues, selectedCode]
  );
  const selectedHfa = selectedLeague
    ? hfaByCode[selectedLeague.league_code] ?? null
    : null;
  const selectedMena = selectedLeague ? menaData[selectedLeague.league_code] ?? null : null;
  const selectedDossier = selectedLeague ? dossiers[selectedLeague.league_code] ?? null : null;

  // Sanitized GeoJSON with ZERO antimeridian streak across Russia/Chukotka/Fiji!
  const countriesGeoJson = useMemo(() => {
    const rawFc = buildUnifiedCountriesCollection(worldAtlas50m) as unknown as GeoJSON.FeatureCollection;
    return sanitizeAntimeridian(rawFc);
  }, []);

  const filteredLeagues = useMemo(() => {
    const q = search.trim().toLowerCase();
    return allLeagues
      .filter((lg) => {
        if (filterMode === "live" && !lg.has_live_2026_27_twin) return false;
        if (filterMode === "tier1" && lg.tier !== 1) return false;
        if (filterMode === "mena" && lg.league_code !== "EGY" && lg.league_code !== "SAU") return false;
        if (!q) return true;
        return `${lg.league_code} ${lg.name} ${lg.country} ${lg.continent}`
          .toLowerCase()
          .includes(q);
      })
      .sort((a, b) => {
        const aMena = a.league_code === "EGY" || a.league_code === "SAU" ? 1 : 0;
        const bMena = b.league_code === "EGY" || b.league_code === "SAU" ? 1 : 0;
        if (aMena !== bMena) return bMena - aMena;
        if (a.has_live_2026_27_twin !== b.has_live_2026_27_twin) {
          return a.has_live_2026_27_twin ? -1 : 1;
        }
        return a.country.localeCompare(b.country) || a.tier - b.tier;
      });
  }, [allLeagues, filterMode, search]);

  useEffect(() => {
    const container = mapContainerRef.current;
    if (!container) return;

    let cancelled = false;
    let mapInstance: LeafletNS.Map | null = null;

    const wheelGuard = (ev: WheelEvent) => {
      ev.preventDefault();
    };
    container.addEventListener("wheel", wheelGuard, { passive: false });

    import("leaflet").then((mod) => {
      if (cancelled || !mapContainerRef.current) return;
      const L = (mod.default ?? mod) as typeof LeafletNS;
      leafletRef.current = L;

      const el = mapContainerRef.current as HTMLDivElement & {
        _leaflet_id?: number;
      };
      if (el._leaflet_id) {
        delete el._leaflet_id;
      }

      mapInstance = L.map(el, {
        center: PRESETS.world.center,
        zoom: PRESETS.world.zoom,
        minZoom: 1,
        maxZoom: 18,
        zoomSnap: 0.5,
        zoomDelta: 1,
        scrollWheelZoom: true,
        wheelPxPerZoomLevel: 100,
        wheelDebounceTime: 40,
        doubleClickZoom: true,
        boxZoom: true,
        touchZoom: true,
        keyboard: true,
        zoomControl: false,
        preferCanvas: true,
        worldCopyJump: false,
        maxBounds: [
          [-80, -180],
          [85, 195],
        ],
        maxBoundsViscosity: 0.4,
      });

      markersLayerRef.current = L.layerGroup().addTo(mapInstance);
      mapRef.current = mapInstance;

      mapInstance.on("zoomend", () => {
        if (mapInstance) setZoomReadout(Number(mapInstance.getZoom().toFixed(1)));
      });
      setZoomReadout(Number(mapInstance.getZoom().toFixed(1)));

      setMapReady(true);
    });

    return () => {
      cancelled = true;
      container.removeEventListener("wheel", wheelGuard);
      if (mapInstance) {
        mapInstance.remove();
        mapInstance = null;
      }
      mapRef.current = null;
      baseLayerRef.current = null;
      labelLayerRef.current = null;
      geoLayerRef.current = null;
      markersLayerRef.current = null;
      setMapReady(false);
    };
  }, []);

  // Crisp Native Basemaps (NO ugly CSS invert filter!)
  useEffect(() => {
    const L = leafletRef.current;
    const map = mapRef.current;
    if (!L || !map || !mapReady) return;

    if (baseLayerRef.current) {
      map.removeLayer(baseLayerRef.current);
      baseLayerRef.current = null;
    }
    if (labelLayerRef.current) {
      map.removeLayer(labelLayerRef.current);
      labelLayerRef.current = null;
    }

    const isDark = chartTheme.isDark;
    let baseUrl = "";
    let attr = "";
    let labelsUrl: string | null = null;

    if (basemap === "satellite") {
      baseUrl = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}";
      attr = "Imagery &copy; Esri, Maxar";
      labelsUrl = "";
    } else if (basemap === "terrain") {
      baseUrl = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Physical_Map/MapServer/tile/{z}/{y}/{x}";
      attr = "Terrain &copy; Esri World Topo";
      labelsUrl = null;
    } else if (basemap === "dark") {
      baseUrl = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}";
      attr = "Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ";
      labelsUrl = "";
    } else if (basemap === "clean") {
      baseUrl = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}";
      attr = "Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ";
      labelsUrl = "";
    } else {
      baseUrl = isDark
        ? "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}"
        : "https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}";
      attr = "Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ";
      labelsUrl = "";
    }

    baseLayerRef.current = L.tileLayer(baseUrl, {
      attribution: attr,
      maxZoom: 18,
      noWrap: true,
    }).addTo(map);

    if (labelsUrl) {
      labelLayerRef.current = L.tileLayer(labelsUrl, {
        maxZoom: 18,
        opacity: 0.95,
        zIndex: 420,
        noWrap: true,
      }).addTo(map);
    }
  }, [mapReady, basemap, chartTheme.isDark]);

  // Distinct, High-Contrast Country Borders & Choropleth Overlays
  useEffect(() => {
    const L = leafletRef.current;
    const map = mapRef.current;
    if (!L || !map || !mapReady) return;

    if (geoLayerRef.current) {
      map.removeLayer(geoLayerRef.current);
      geoLayerRef.current = null;
    }

    const selectedAtlasCountry = selectedLeague
      ? toAtlasCountryName(selectedLeague.country)
      : "";
    const isDark = chartTheme.isDark;

    geoLayerRef.current = L.geoJSON(countriesGeoJson, {
      style: (feat) => {
        const name = String(feat?.properties?.name ?? "Unknown");
        const stats = countryStats[name];
        const isSel = name === selectedAtlasCountry;

        if (!stats) {
          return {
            fillOpacity: 0,
            color: isDark ? "rgba(255,255,255,0.10)" : "rgba(15,23,42,0.14)",
            weight: 0.45,
          };
        }

        const avgHfa = stats.hfaCount > 0 ? stats.hfaSum / stats.hfaCount : null;
        const depth = stats.leagues.length;

        let fillColor = "#10B981";
        if (overlayMode === "status") {
          fillColor = stats.hasLive ? "#10B981" : "#38BDF8";
        } else if (overlayMode === "hfa") {
          const v = avgHfa ?? minHfa;
          const t = Math.max(0, Math.min(1, (v - minHfa) / Math.max(maxHfa - minHfa, 0.001)));
          fillColor = t > 0.66 ? "#F59E0B" : t > 0.33 ? "#10B981" : "#38BDF8";
        } else if (overlayMode === "depth") {
          fillColor = depth >= 4 ? "#F59E0B" : depth >= 2 ? "#10B981" : "#94A3B8";
        }

        const strokeColor = isSel
          ? "#FFFFFF"
          : isDark
            ? "rgba(255,255,255,0.42)"
            : "rgba(15,23,42,0.45)";

        return {
          fillColor,
          fillOpacity:
            overlayMode === "clean"
              ? isSel
                ? 0.22
                : 0
              : isSel
                ? 0.42
                : isDark
                  ? 0.24
                  : 0.26,
          color: isSel && !isDark && basemap !== "satellite" ? "#0A0A0A" : strokeColor,
          weight: isSel ? 2.4 : 0.85,
        };
      },
      onEachFeature: (feat, layer) => {
        const name = String(normalizeCountryName(feat.properties?.name, feat.id) ?? "Unknown");
        const stats = countryStats[name];
        const avgHfa =
          stats && stats.hfaCount > 0 ? stats.hfaSum / stats.hfaCount : null;

        layer.on({
          mouseover: () => {
            const firstLg = stats?.leagues[0];
            const coord = firstLg ? LEAGUE_COORDS[firstLg.league_code] : undefined;
            setHoveredInfo({
              code: firstLg?.league_code,
              iso2: coord?.iso2,
              title: name,
              detail: stats
                ? `${stats.leagues.map((l) => l.league_code).join(" · ")}${
                    avgHfa != null ? ` · +${fmtGoals(avgHfa)} HFA` : ""
                  }`
                : `Not in ${allLeagues.length}-league corpus`,
              sub: stats?.hasLive ? "2026/27 Live Telemetry Active" : undefined,
            });
          },
          mouseout: () => setHoveredInfo(null),
          click: () => {
            const firstCode = stats?.leagues[0]?.league_code;
            if (firstCode) setSelectedCode(firstCode);
          },
        });
      },
    }).addTo(map);
  }, [
    mapReady,
    countriesGeoJson,
    countryStats,
    overlayMode,
    selectedLeague,
    minHfa,
    maxHfa,
    chartTheme.isDark,
    basemap,
    allLeagues.length,
  ]);

  // Crisp Non-Overlapping League Shields & Flags Directly on the Map
  useEffect(() => {
    const L = leafletRef.current;
    const map = mapRef.current;
    const group = markersLayerRef.current;
    if (!L || !map || !group || !mapReady) return;

    group.clearLayers();
    const isDark = chartTheme.isDark;

    for (const lg of filteredLeagues) {
      const coord = LEAGUE_COORDS[lg.league_code];
      if (!coord) continue;
      const isSelected = lg.league_code === selectedCode;

      // At low zoom (world view), only show Tier 1 + currently selected league so Europe never piles up
      if (zoomReadout <= 3 && lg.tier > 1 && !isSelected) continue;

      const isLive = lg.has_live_2026_27_twin;
      const logoUrl = resolveLeagueBadgeUrl(lg.league_code);
      const flagUrl = getFlagUrl(coord.iso2);

      const isSpotlight = ["E0", "SP1", "D1", "I1", "F1", "EGY", "SAU", "BRA", "ARG", "USA", "JPN"].includes(lg.league_code);
      const showPill = isSelected || zoomReadout >= 4 || (isSpotlight && zoomReadout >= 3);

      const bg = isSelected
        ? isDark ? "#FFFFFF" : "#0A0A0A"
        : isDark ? "rgba(18,18,22,0.92)" : "rgba(255,255,255,0.96)";
      const fg = isSelected
        ? isDark ? "#0A0A0A" : "#FFFFFF"
        : isDark ? "#F5F5F5" : "#0A0A0A";
      const border = isSelected
        ? isDark ? "2px solid #FFFFFF" : "2px solid #0A0A0A"
        : isLive
          ? "1.5px solid #10B981"
          : isDark ? "1px solid rgba(148,163,184,0.55)" : "1px solid rgba(15,23,42,0.35)";
      const shadow = isSelected
        ? "0 0 0 4px rgba(16,185,129,0.28), 0 6px 18px rgba(0,0,0,0.55)"
        : "0 2px 8px rgba(0,0,0,0.42)";

      const logoHtml = logoUrl
        ? `<img src="${logoUrl}" alt="${lg.league_code}" style="width:${showPill ? 16 : 16}px;height:${showPill ? 16 : 16}px;object-fit:contain;border-radius:3px;background:#FFFFFF;padding:1px;flex-shrink:0;" />`
        : flagUrl
          ? `<img src="${flagUrl}" alt="${lg.country}" style="width:15px;height:11px;object-fit:cover;border-radius:2px;flex-shrink:0;" />`
          : `<span style="width:7px;height:7px;border-radius:9999px;background:${fg};display:inline-block;"></span>`;

      const flagMini = flagUrl && logoUrl && showPill
        ? `<img src="${flagUrl}" alt="" style="width:13px;height:9px;object-fit:cover;border-radius:1.5px;flex-shrink:0;" />`
        : "";

      const liveDot = isLive
        ? `<span style="width:5px;height:5px;border-radius:9999px;background:#10B981;display:inline-block;flex-shrink:0;"></span>`
        : "";

      const html = showPill
        ? `<div style="display:inline-flex;align-items:center;gap:5px;padding:3px 7px 3px 4px;border:${border};background:${bg};color:${fg};font-family:${chartTheme.fontSans};font-size:${isSelected ? "10.5px" : "9.5px"};font-weight:800;letter-spacing:0.04em;line-height:1;white-space:nowrap;border-radius:9999px;box-shadow:${shadow};cursor:pointer;">
            ${logoHtml}
            <span>${lg.league_code}</span>
            ${flagMini}
            ${liveDot}
          </div>`
        : `<div style="width:22px;height:22px;border-radius:9999px;border:${border};background:${bg};display:flex;align-items:center;justify-content:center;box-shadow:${shadow};cursor:pointer;overflow:hidden;">
            ${logoHtml}
          </div>`;

      const icon = L.divIcon({
        className: "pitchatlas-pin",
        html,
        iconSize: showPill ? [68, 24] : [22, 22],
        iconAnchor: showPill ? [34, 12] : [11, 11],
      });

      const marker = L.marker([coord.lat, coord.lon], {
        icon,
        zIndexOffset: isSelected ? 1200 : isSpotlight ? 700 : isLive ? 500 : 150,
      });

      marker.on("click", () => {
        setSelectedCode(lg.league_code);
        map.flyTo([coord.lat, coord.lon], Math.max(map.getZoom(), 5), {
          duration: 0.7,
        });
      });

      marker.on("mouseover", () => {
        const hfa = hfaByCode[lg.league_code];
        setHoveredInfo({
          code: lg.league_code,
          iso2: coord.iso2,
          title: `${lg.name}`,
          detail: `${lg.country} (${coord.city}) · Tier ${lg.tier}${
            hfa ? ` · +${fmtGoals(hfa.hfa_goals_latest)} HFA` : ""
          }`,
          sub: lg.title_favourite ? `Leader / Fav: ${lg.title_favourite}` : undefined,
        });
      });

      marker.on("mouseout", () => setHoveredInfo(null));
      marker.addTo(group);
    }
  }, [
    mapReady,
    filteredLeagues,
    selectedCode,
    zoomReadout,
    hfaByCode,
    chartTheme,
  ]);

  useEffect(() => {
    let cancelled = false;
    const isMena = selectedLeague?.league_code === "EGY" || selectedLeague?.league_code === "SAU";
    const hasTwin = Boolean(selectedLeague?.has_live_2026_27_twin) && !isMena;
    const code = selectedLeague?.league_code;
    void Promise.resolve().then(() => {
      if (cancelled) return;
      setShowFullTable(false);
      if (!hasTwin || !code) {
        setLiveTable(null);
        setLoadingTable(false);
        return;
      }
      setLoadingTable(true);
      apiGet<LiveTableRow[]>(`/simulation/live/table/${code}`)
        .then((rows) => {
          if (!cancelled) setLiveTable(rows.slice(0, 8));
        })
        .catch(() => {
          if (!cancelled) setLiveTable(null);
        })
        .finally(() => {
          if (!cancelled) setLoadingTable(false);
        });
    });
    return () => {
      cancelled = true;
    };
  }, [selectedLeague]);

  const applyPreset = useCallback((p: RegionPreset) => {
    setRegion(p);
    const map = mapRef.current;
    if (!map) return;
    const target = PRESETS[p];
    map.flyTo(target.center, target.zoom, { duration: 0.75 });
  }, []);

  const focusLeague = useCallback((lg: LeagueInfo) => {
    setSelectedCode(lg.league_code);
    setDirectoryOpenMobile(false);
    const c = LEAGUE_COORDS[lg.league_code];
    const map = mapRef.current;
    if (!c || !map) return;
    map.flyTo([c.lat, c.lon], 6, { duration: 0.75 });
  }, []);

  const selectedCoord = selectedLeague ? LEAGUE_COORDS[selectedLeague.league_code] : undefined;
  const selectedFlag = getFlagUrl(selectedCoord?.iso2);

  return (
    <div className="flex flex-col lg:h-[calc(100vh-56px)]">
      <style>{`
        .leaflet-container {
          background: ${chartTheme.isDark ? "#0d1117" : "#dbeafe"};
        }
      `}</style>

      {/* Top Tactical Map Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border-subtle bg-surface px-4 py-2 text-xs text-text-primary">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-display text-sm font-bold text-text-primary">
            Atlas Observatory
          </span>
          <span className="rounded border border-border-subtle bg-canvas px-1.5 py-0.5 font-mono text-[10px] font-semibold text-text-secondary">
            {allLeagues.length} LEAGUES
          </span>
          <span className="hidden text-text-muted sm:inline" aria-hidden="true">|</span>

          <div
            className="flex items-center rounded-md border border-border-strong bg-canvas p-0.5"
            role="group"
            aria-label="Basemap style"
          >
            {(
              [
                { id: "atlas", label: "Atlas" },
                { id: "clean", label: "Clean" },
                { id: "dark", label: "Dark" },
                { id: "terrain", label: "Terrain" },
                { id: "satellite", label: "Satellite" },
              ] as const
            ).map((b) => (
              <button
                key={b.id}
                type="button"
                aria-pressed={basemap === b.id}
                onClick={() => setBasemap(b.id)}
                className={`rounded px-2.5 py-1 font-mono text-[11px] font-medium transition-colors ${
                  basemap === b.id
                    ? "bg-text-primary text-text-inverse font-semibold"
                    : "text-text-secondary hover:text-text-primary"
                }`}
              >
                {b.label}
              </button>
            ))}
          </div>

          <div
            className="flex items-center rounded-md border border-border-strong bg-canvas p-0.5"
            role="group"
            aria-label="Choropleth overlay"
          >
            {(
              [
                { id: "status", label: "Coverage" },
                { id: "hfa", label: "HFA" },
                { id: "depth", label: "Pyramids" },
                { id: "clean", label: "Clean Borders" },
              ] as const
            ).map((m) => (
              <button
                key={m.id}
                type="button"
                aria-pressed={overlayMode === m.id}
                onClick={() => setOverlayMode(m.id)}
                className={`rounded px-2.5 py-1 font-mono text-[11px] font-medium transition-colors ${
                  overlayMode === m.id
                    ? "bg-text-primary text-text-inverse font-semibold"
                    : "text-text-secondary hover:text-text-primary"
                }`}
              >
                {m.label}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={() => setDirectoryOpenMobile((v) => !v)}
            aria-expanded={directoryOpenMobile}
            aria-controls="observatory-directory"
            className="rounded-md border border-border-strong bg-canvas px-2.5 py-1 font-mono text-[11px] text-text-primary lg:hidden"
          >
            {directoryOpenMobile ? "Hide List" : `Leagues (${allLeagues.length})`}
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-1">
          {(Object.keys(PRESETS) as RegionPreset[]).map((key) => (
            <button
              key={key}
              type="button"
              onClick={() => applyPreset(key)}
              aria-pressed={region === key}
              className={`rounded px-2.5 py-1 font-mono text-[11px] transition-colors ${
                region === key
                  ? "bg-text-primary font-semibold text-text-inverse"
                  : "text-text-secondary hover:bg-elevated hover:text-text-primary"
              }`}
            >
              {PRESETS[key].label}
            </button>
          ))}
          <span className="ml-2 hidden font-mono text-[11px] text-text-muted md:inline">
            Z{zoomReadout}
          </span>
        </div>
      </div>

      {/* Main 3-Pane Observatory Grid */}
      <div className="grid min-h-0 flex-1 lg:grid-cols-[276px_1fr_348px]">
        {/* Left Directory */}
        <aside
          id="observatory-directory"
          className={`${
            directoryOpenMobile ? "flex h-[360px]" : "hidden"
          } flex-col border-b border-border-subtle bg-surface text-text-primary lg:flex lg:h-auto lg:min-h-0 lg:border-b-0 lg:border-r`}
        >
          <div className="border-b border-border-subtle p-3">
            <label htmlFor="observatory-search" className="sr-only">
              Search leagues
            </label>
            <input
              id="observatory-search"
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={`Search ${allLeagues.length} leagues (Egypt, Saudi, E0...)`}
              className="w-full rounded-md border border-border-strong bg-canvas px-2.5 py-1.5 text-xs text-text-primary placeholder:text-text-muted focus:border-border-focus focus:outline-none"
            />
            <div className="mt-2 grid grid-cols-4 overflow-hidden rounded-md border border-border-strong bg-canvas font-mono text-[10px]">
              {(
                [
                  { id: "all", label: "All" },
                  { id: "live", label: "Live" },
                  { id: "tier1", label: "Tier 1" },
                  { id: "mena", label: "EG/SA" },
                ] as const
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  aria-pressed={filterMode === opt.id}
                  onClick={() => setFilterMode(opt.id)}
                  className={`py-1 font-semibold transition-colors ${
                    filterMode === opt.id
                      ? "bg-text-primary text-text-inverse"
                      : "text-text-secondary hover:text-text-primary"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          <div className="custom-scrollbar flex-1 divide-y divide-border-subtle overflow-y-auto">
            {filteredLeagues.length === 0 ? (
              <p className="p-4 text-xs text-text-muted">
                No leagues match the current filter.
              </p>
            ) : (
              filteredLeagues.map((lg) => {
                const active = lg.league_code === selectedCode;
                const hfa = hfaByCode[lg.league_code];
                const coord = LEAGUE_COORDS[lg.league_code];
                const flag = getFlagUrl(coord?.iso2);
                return (
                  <button
                    key={lg.league_code}
                    type="button"
                    aria-current={active ? "true" : undefined}
                    onClick={() => focusLeague(lg)}
                    className={`flex w-full items-center justify-between gap-2 px-3 py-2 text-left transition-colors ${
                      active ? "bg-elevated ring-1 ring-inset ring-border-strong" : "hover:bg-elevated/60"
                    }`}
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5">
                        <LeagueBadge code={lg.league_code} compact />
                        <span className="truncate text-xs font-semibold text-text-primary">
                          {lg.name}
                        </span>
                      </div>
                      <div className="mt-1 flex items-center gap-1.5 font-mono text-[10px] text-text-muted">
                        {flag && (
                          <img
                            src={flag}
                            alt={lg.country}
                            width={14}
                            height={10}
                            className="h-[10px] w-[14px] rounded-[1.5px] object-cover"
                          />
                        )}
                        <span className="truncate">{lg.country}</span>
                        <span>&middot; T{lg.tier}</span>
                        {hfa && <span>&middot; +{fmtGoals(hfa.hfa_goals_latest)}</span>}
                      </div>
                    </div>
                    {lg.has_live_2026_27_twin && (
                      <span
                        className="h-2 w-2 shrink-0 rounded-full bg-emerald-500"
                        title="Live 2026/27 Telemetry"
                      />
                    )}
                  </button>
                );
              })
            )}
          </div>
        </aside>

        {/* Center Interactive Map Canvas */}
        <section className="relative flex h-[500px] flex-col bg-canvas lg:h-auto lg:min-h-0">
          <div className="map-viewport relative flex-1 overflow-hidden">
            <div ref={mapContainerRef} className="z-0 h-full w-full" />

            {hoveredInfo && (
              <div className="pointer-events-none absolute left-3 top-3 z-[500] max-w-[300px] rounded-xl border border-border-strong bg-surface/95 px-3.5 py-2.5 text-xs text-text-primary shadow-lg backdrop-blur-md">
                <div className="flex items-center gap-2">
                  {hoveredInfo.code && <LeagueBadge code={hoveredInfo.code} compact />}
                  {hoveredInfo.iso2 && (
                    <img
                      src={getFlagUrl(hoveredInfo.iso2) ?? ""}
                      alt=""
                      width={16}
                      height={11}
                      className="h-[11px] w-[16px] rounded-[2px] object-cover"
                    />
                  )}
                  <span className="truncate font-semibold">{hoveredInfo.title}</span>
                </div>
                <div className="mt-1 font-mono text-[10.5px] text-text-secondary">
                  {hoveredInfo.detail}
                </div>
                {hoveredInfo.sub && (
                  <div className="mt-0.5 font-mono text-[10px] font-semibold text-emerald-500">
                    {hoveredInfo.sub}
                  </div>
                )}
              </div>
            )}

            <div className="absolute bottom-8 right-3 z-[500] flex flex-col overflow-hidden rounded-lg border border-border-strong bg-surface shadow-md">
              <button
                type="button"
                onClick={() => mapRef.current?.zoomIn()}
                disabled={zoomReadout >= 18}
                title="Zoom in (Shift+drag for box zoom)"
                className="flex h-8 w-8 items-center justify-center border-b border-border-subtle font-mono text-sm font-bold text-text-primary transition-colors hover:bg-elevated disabled:cursor-not-allowed disabled:opacity-40"
                aria-label="Zoom in"
              >
                +
              </button>
              <button
                type="button"
                onClick={() => mapRef.current?.zoomOut()}
                disabled={zoomReadout <= 1}
                title="Zoom out"
                className="flex h-8 w-8 items-center justify-center border-b border-border-subtle font-mono text-sm font-bold text-text-primary transition-colors hover:bg-elevated disabled:cursor-not-allowed disabled:opacity-40"
                aria-label="Zoom out"
              >
                &minus;
              </button>
              <button
                type="button"
                onClick={() => applyPreset("world")}
                className="flex h-8 w-8 items-center justify-center font-mono text-[10px] font-semibold text-text-secondary transition-colors hover:bg-elevated hover:text-text-primary"
                aria-label="Reset camera"
              >
                1:1
              </button>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border-subtle bg-surface px-3 py-1.5 font-mono text-[10px] text-text-muted">
            <div className="flex flex-wrap items-center gap-4">
              {overlayMode === "hfa" ? (
                <>
                  <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-amber-500" />High HFA</span>
                  <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-emerald-500" />Mid HFA</span>
                  <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-sky-400" />Low HFA</span>
                </>
              ) : overlayMode === "depth" ? (
                <>
                  <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-amber-500" />4+ Tiers</span>
                  <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-emerald-500" />2&ndash;3 Tiers</span>
                  <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-slate-400" />1 Tier</span>
                </>
              ) : (
                <>
                  <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-emerald-500" />Live 2026/27 ({liveCount})</span>
                  <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-sky-400" />Archive ({archiveCount})</span>
                </>
              )}
              <span className="flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full ring-2 ring-text-primary" />
                Selected
              </span>
            </div>
            <span>
              {basemap === "satellite"
                ? "Esri Satellite + Labels"
                : basemap === "terrain"
                  ? "Esri World Terrain"
                  : basemap === "dark"
                    ? "Esri Dark Gray Canvas"
                    : basemap === "clean"
                      ? "Esri Light Gray Canvas"
                  : chartTheme.isDark
                    ? "Esri Dark Gray Canvas"
                    : "Esri World Topo"}{" "}
              &middot; Antimeridian-Clean 50m Borders &middot; Zoom &ge; 4 expands lower tiers
            </span>
          </div>
        </section>

        {/* Right Telemetry Inspector */}
        <aside className="flex flex-col border-t border-border-subtle bg-surface text-text-primary lg:min-h-0 lg:border-l lg:border-t-0">
          {selectedLeague && (
            <>
              <div className="border-b border-border-subtle p-4">
                <div className="flex items-center justify-between gap-2">
                  <LeagueBadge code={selectedLeague.league_code} />
                  <span className="font-mono text-[10.5px] text-text-muted">
                    Tier {selectedLeague.tier} &middot; {selectedLeague.format}
                  </span>
                </div>
                <h2 className="mt-2 font-display text-lg font-bold leading-snug text-text-primary">
                  {selectedLeague.name}
                </h2>
                <div className="mt-1 flex items-center gap-2 text-xs text-text-secondary">
                  {selectedFlag && (
                    <img
                      src={selectedFlag}
                      alt={selectedLeague.country}
                      width={18}
                      height={12}
                      className="h-[12px] w-[18px] rounded-[2px] object-cover ring-1 ring-border-subtle"
                    />
                  )}
                  <span>
                    {selectedLeague.country}
                    {selectedCoord ? ` · ${selectedCoord.city}` : ""} &middot; {selectedLeague.continent}
                  </span>
                </div>
              </div>

              <div className="custom-scrollbar flex-1 space-y-5 overflow-y-auto p-4">
                {selectedHfa && (
                  <div className="space-y-3">
                    <div className="flex justify-between border-b border-border-subtle pb-1 font-mono text-[10px] uppercase tracking-wider text-text-muted">
                      <span>Home-Field Profile</span>
                      <span>{selectedHfa.latest_season}</span>
                    </div>

                    <div className="grid grid-cols-2 gap-3 font-mono">
                      <div className="rounded-lg border border-border-subtle bg-canvas p-2.5">
                        <div className="text-[10px] text-text-muted">HFA Goals</div>
                        <div className="num text-base font-bold text-text-primary">
                          +{fmtGoals(selectedHfa.hfa_goals_latest)}
                        </div>
                        <div className="num text-[10px] text-text-muted">
                          {fmtGoals(selectedHfa.avg_home_goals)}H / {fmtGoals(selectedHfa.avg_away_goals)}A
                        </div>
                      </div>
                      <div className="rounded-lg border border-border-subtle bg-canvas p-2.5">
                        <div className="text-[10px] text-text-muted">HFA Elo Eq.</div>
                        <div className="num text-base font-bold text-text-primary">
                          +{fmtNum(selectedHfa.hfa_elo_latest, 1)}
                        </div>
                        <div className="num text-[10px] text-text-muted">
                          {fmtInt(selectedHfa.n_matches)} matches
                        </div>
                      </div>
                    </div>

                    <div>
                      <div className="mb-1 flex justify-between font-mono text-[10px] text-text-secondary">
                        <span>H {fmtPct(selectedHfa.home_win_pct_latest)}</span>
                        <span>D {fmtPct(selectedHfa.draw_pct_latest)}</span>
                        <span>A {fmtPct(selectedHfa.away_win_pct_latest)}</span>
                      </div>
                      <div className="flex h-2 w-full overflow-hidden rounded-full border border-border-subtle bg-canvas">
                        <div className="bg-emerald-500" style={{ width: `${selectedHfa.home_win_pct_latest * 100}%` }} />
                        <div className="bg-border-strong" style={{ width: `${selectedHfa.draw_pct_latest * 100}%` }} />
                        <div className="bg-sky-500" style={{ width: `${selectedHfa.away_win_pct_latest * 100}%` }} />
                      </div>
                    </div>
                  </div>
                )}

                {/* Unified Full Standings + Historical Elo + Recent Fixtures for ALL 40 Leagues */}
                {(selectedDossier || selectedMena) && (() => {
                  const histMatches = selectedDossier?.historical_matches ?? selectedMena?.historical_matches;
                  const histStart = selectedDossier?.historical_start ?? selectedMena?.historical_start;
                  const histEnd = selectedDossier?.historical_end ?? selectedMena?.as_of_date ?? "";
                  const histSeasons = selectedDossier?.historical_seasons ?? selectedMena?.historical_seasons;
                  const standings = (selectedDossier?.table?.length ? selectedDossier.table : selectedMena?.table) ?? [];
                  const histElo = (selectedDossier?.historical_elo_top?.length ? selectedDossier.historical_elo_top : selectedMena?.historical_elo_top) ?? [];
                  const recent = (selectedDossier?.recent?.length ? selectedDossier.recent : selectedMena?.recent) ?? [];
                  const seasonLbl = selectedDossier?.latest_season ?? "2026/27";
                  const asOfLbl = selectedDossier?.as_of_date ?? selectedMena?.as_of_date ?? "";
                  const hasForecast = Boolean(selectedLeague.has_live_2026_27_twin && liveTable && liveTable.length > 0);
                  const activeTab = hasForecast ? tableTab : "standings";
                  const visibleStandings = showFullTable ? standings : standings.slice(0, 10);

                  return (
                    <div className="space-y-4">
                      {histMatches ? (
                        <div className="rounded-lg border border-border-subtle bg-canvas p-2.5 font-mono text-[10.5px]">
                          <div className="text-[9.5px] uppercase tracking-wider text-text-muted">
                            Full Historical Archive Harvested
                          </div>
                          <div className="mt-0.5 font-bold text-text-primary">
                            {histMatches.toLocaleString("en-US")} matches &middot;{" "}
                            {histStart?.slice(0, 4)}&ndash;{histEnd.slice(0, 4)}
                            {histSeasons ? ` · ${histSeasons} seasons` : ""}
                          </div>
                        </div>
                      ) : null}

                      {hasForecast && (
                        <div className="grid grid-cols-2 overflow-hidden rounded-md border border-border-strong bg-canvas font-mono text-[10px]">
                          <button
                            type="button"
                            onClick={() => setTableTab("standings")}
                            className={`py-1 font-semibold transition-colors ${
                              activeTab === "standings"
                                ? "bg-text-primary text-text-inverse"
                                : "text-text-secondary hover:text-text-primary"
                            }`}
                          >
                            Standings ({seasonLbl})
                          </button>
                          <button
                            type="button"
                            onClick={() => setTableTab("forecast")}
                            className={`py-1 font-semibold transition-colors ${
                              activeTab === "forecast"
                                ? "bg-text-primary text-text-inverse"
                                : "text-text-secondary hover:text-text-primary"
                            }`}
                          >
                            Live Title Race
                          </button>
                        </div>
                      )}

                      {activeTab === "standings" && standings.length > 0 && (
                        <div>
                          <div className="mb-2 flex justify-between border-b border-border-subtle pb-1 font-mono text-[10px] uppercase tracking-wider text-text-primary">
                            <span>{seasonLbl} Standings</span>
                            <span>{asOfLbl ? `As of ${asOfLbl}` : `${standings.length} clubs`}</span>
                          </div>
                          <table className="w-full text-xs">
                            <thead>
                              <tr className="border-b border-border-subtle font-mono text-[10px] uppercase text-text-muted">
                                <th className="py-1 pr-1.5 text-left font-medium">#</th>
                                <th className="py-1 text-left font-medium">Club</th>
                                <th className="py-1 text-right font-medium">P</th>
                                <th className="py-1 text-right font-medium">GD</th>
                                <th className="py-1 pl-2 text-right font-medium">Pts</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-border-subtle/70">
                              {visibleStandings.map((row, idx) => (
                                <tr key={row.team}>
                                  <td className="num py-1.5 pr-1.5 text-text-muted">{idx + 1}</td>
                                  <td className="py-1.5 font-medium text-text-primary">
                                    <span className="inline-flex items-center gap-1.5">
                                      <ClubCrest name={row.team} size={18} />
                                      <span className="max-w-[132px] truncate">{row.team}</span>
                                    </span>
                                  </td>
                                  <td className="num py-1.5 text-right text-text-muted">{row.played}</td>
                                  <td className="num py-1.5 text-right text-text-secondary">
                                    {row.gd > 0 ? `+${row.gd}` : row.gd}
                                  </td>
                                  <td className="num py-1.5 pl-2 text-right font-bold text-text-primary">
                                    {row.pts}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                          {standings.length > 10 && (
                            <button
                              type="button"
                              onClick={() => setShowFullTable((v) => !v)}
                              className="mt-2 w-full rounded border border-border-subtle bg-canvas py-1 font-mono text-[10px] font-semibold text-text-secondary transition-colors hover:border-border-strong hover:text-text-primary"
                            >
                              {showFullTable
                                ? "Show Top 10"
                                : `Show Full Table (${standings.length} clubs)`}
                            </button>
                          )}
                        </div>
                      )}

                      {activeTab === "forecast" && (
                        <div>
                          <div className="mb-2 flex justify-between border-b border-border-subtle pb-1 font-mono text-[10px] uppercase tracking-wider text-text-primary">
                            <span>Live Title Race</span>
                            <span>{fmtDate(selectedLeague.live_as_of_date)}</span>
                          </div>
                          {loadingTable ? (
                            <div className="font-mono text-xs text-text-muted">Loading standings...</div>
                          ) : liveTable && liveTable.length > 0 ? (
                            <table className="w-full text-xs">
                              <thead>
                                <tr className="border-b border-border-subtle font-mono text-[10px] uppercase text-text-muted">
                                  <th className="py-1 pr-2 text-left font-medium">#</th>
                                  <th className="py-1 text-left font-medium">Club</th>
                                  <th className="py-1 text-right font-medium">xPts</th>
                                  <th className="py-1 pl-2 text-right font-medium">Title %</th>
                                </tr>
                              </thead>
                              <tbody className="divide-y divide-border-subtle/70">
                                {liveTable.map((row, idx) => (
                                  <tr key={row.team}>
                                    <td className="num py-1.5 pr-2 text-text-muted">{idx + 1}</td>
                                    <td className="py-1.5 font-medium text-text-primary">
                                      <span className="inline-flex items-center gap-1.5">
                                        <ClubCrest name={row.team} size={18} />
                                        <span className="max-w-[130px] truncate">{row.team}</span>
                                      </span>
                                    </td>
                                    <td className="num py-1.5 text-right text-text-secondary">
                                      {fmtNum(row.expected_points, 1)}
                                    </td>
                                    <td className="num py-1.5 pl-2 text-right font-bold text-text-primary">
                                      {fmtPct(row.title_prob)}
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          ) : (
                            <div className="font-mono text-xs text-text-muted">Standings unavailable.</div>
                          )}
                        </div>
                      )}

                      {histElo.length > 0 && (
                        <div>
                          <div className="mb-2 border-b border-border-subtle pb-1 font-mono text-[10px] uppercase tracking-wider text-text-muted">
                            All-Time Historical Elo ({histStart?.slice(0, 4)}&ndash;{histEnd.slice(0, 4)})
                          </div>
                          <div className="space-y-1">
                            {histElo.slice(0, 5).map((row, i) => (
                              <div
                                key={row.team}
                                className="flex items-center justify-between gap-2 rounded border border-border-subtle bg-canvas px-2 py-1 text-[11px]"
                              >
                                <span className="inline-flex items-center gap-1.5 truncate font-medium text-text-primary">
                                  <span className="font-mono text-[10px] text-text-muted">{i + 1}.</span>
                                  <ClubCrest name={row.team} size={16} />
                                  <span className="truncate">{row.team}</span>
                                </span>
                                <span className="num shrink-0 font-mono font-bold text-text-primary">
                                  {row.elo.toFixed(0)}
                                </span>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}

                      {recent.length > 0 && (
                        <div>
                          <div className="mb-2 border-b border-border-subtle pb-1 font-mono text-[10px] uppercase tracking-wider text-text-muted">
                            Latest Completed Fixtures
                          </div>
                          <div className="space-y-1.5">
                            {recent.slice(0, 5).map((m, i) => (
                              <div
                                key={`${m.date}-${m.home}-${i}`}
                                className="flex items-center justify-between gap-2 rounded border border-border-subtle bg-canvas px-2 py-1.5 text-[11px]"
                              >
                                <span className="truncate font-medium text-text-primary">
                                  {m.home} vs {m.away}
                                </span>
                                <span className="num shrink-0 font-mono font-bold text-text-primary">
                                  {m.hg}&ndash;{m.ag}
                                </span>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })()}
              </div>

              <div className="space-y-2 border-t border-border-subtle p-3">
                {!selectedMena && selectedLeague.has_live_2026_27_twin && (
                  <Link
                    href={`/simulation/live/${selectedLeague.league_code}`}
                    className="block w-full rounded-md bg-text-primary py-2 text-center text-xs font-semibold text-text-inverse transition-opacity hover:opacity-90"
                  >
                    Open Full Live Twin &rarr;
                  </Link>
                )}
                <div className="grid grid-cols-2 gap-2">
                  <Link
                    href={`/ratings?q=${encodeURIComponent(selectedLeague.league_code)}`}
                    className="rounded-md border border-border-strong py-1.5 text-center font-mono text-[10px] text-text-secondary transition-colors hover:border-text-primary hover:text-text-primary"
                  >
                    Club Ratings
                  </Link>
                  <Link
                    href="/international"
                    className="rounded-md border border-border-strong py-1.5 text-center font-mono text-[10px] text-text-secondary transition-colors hover:border-text-primary hover:text-text-primary"
                  >
                    Nations Atlas
                  </Link>
                </div>
              </div>
            </>
          )}
        </aside>
      </div>
    </div>
  );
}
