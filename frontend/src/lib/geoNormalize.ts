import { feature, merge } from "topojson-client";
import type { GeometryCollection, Topology } from "topojson-specification";
import type { Feature, FeatureCollection, GeoJsonProperties, Geometry } from "geojson";

export const PALESTINE_ALIASES = new Set([
  "Israel",
  "West Bank",
  "Gaza",
  "Gaza Strip",
  "State of Palestine",
  "Occupied Palestinian Territory",
  "Palestinian Territories",
  "ISR",
  "PSE",
  "IL",
  "PS",
]);

export function normalizeCountryName(raw: unknown, id?: string | number | null): string {
  const s = String(raw ?? "").trim();
  const sid = String(id ?? "").trim();
  if (PALESTINE_ALIASES.has(s) || sid === "376" || sid === "275") return "Palestine";
  if (s === "United States of America") return "United States";
  if (s === "Czechia") return "Czech Republic";
  if (s === "Côte d'Ivoire" || s === "Cote d'Ivoire") return "Ivory Coast";
  if (s === "Türkiye") return "Turkey";
  if (s === "Korea, Republic of") return "South Korea";
  return s;
}

export function buildUnifiedCountriesCollection(
  topologyInput: unknown
): FeatureCollection<Geometry, GeoJsonProperties> {
  const topology = topologyInput as Topology<{ countries: GeometryCollection }>;
  const countriesObj = topology.objects.countries;
  const fc = feature(topology, countriesObj) as unknown as FeatureCollection<Geometry, GeoJsonProperties>;

  const palGeoms = countriesObj.geometries.filter((g) => {
    if (g.type !== "Polygon" && g.type !== "MultiPolygon") return false;
    const gid = String((g as { id?: unknown }).id ?? "").trim();
    const rawName = String(((g as { properties?: { name?: unknown } }).properties?.name ?? "")).trim();
    return gid === "376" || gid === "275" || PALESTINE_ALIASES.has(rawName);
  });

  const features: Feature<Geometry, GeoJsonProperties>[] = [];
  let mergedAdded = false;

  for (const f of fc.features) {
    const gid = String(f.id ?? "").trim();
    const rawName = String((f.properties as { name?: unknown } | null)?.name ?? "").trim();
    if (gid === "010" || rawName === "Antarctica") continue;

    const isPal = gid === "376" || gid === "275" || PALESTINE_ALIASES.has(rawName);
    if (isPal) {
      if (!mergedAdded && palGeoms.length > 0) {
        try {
          const mergedGeom = merge(
            topology,
            palGeoms as unknown as Parameters<typeof merge>[1]
          );
          features.push({
            type: "Feature",
            id: "275",
            properties: { ...(f.properties ?? {}), name: "Palestine" },
            geometry: mergedGeom,
          });
          mergedAdded = true;
        } catch {
          features.push({
            ...f,
            properties: { ...(f.properties ?? {}), name: "Palestine" },
          });
        }
      }
      continue;
    }

    features.push({
      ...f,
      properties: { ...(f.properties ?? {}), name: normalizeCountryName(rawName, gid) },
    });
  }

  return { type: "FeatureCollection", features };
}
