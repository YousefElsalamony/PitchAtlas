export function fmtInt(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return "\u2014";
  return Math.round(n).toLocaleString("en-US");
}

export function fmtNum(n: number | null | undefined, digits = 1): string {
  if (n == null || !Number.isFinite(n)) return "\u2014";
  return n.toFixed(digits);
}

export function fmtSigned(n: number | null | undefined, digits = 3): string {
  if (n == null || !Number.isFinite(n)) return "\u2014";
  const sign = n > 0 ? "+" : "";
  return `${sign}${n.toFixed(digits)}`;
}

export function fmtPVal(p: number | null | undefined): string {
  if (p == null || !Number.isFinite(p)) return "\u2014";
  if (p === 0) return "< 1e-15";
  if (p < 0.001) return p.toExponential(2);
  return p.toFixed(3);
}

export function fmtSci(n: number | null | undefined, digits = 2): string {
  if (n == null || !Number.isFinite(n)) return "\u2014";
  if (n === 0) return "0";
  return Math.abs(n) < 0.001 || Math.abs(n) >= 1e6 ? n.toExponential(digits) : n.toFixed(digits + 1);
}

export function fmtBytes(bytes: number | null | undefined): string {
  if (bytes == null || !Number.isFinite(bytes)) return "\u2014";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return "\u2014";
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!match) return iso;
  const year = Number(match[1]);
  const month = Number(match[2]) - 1;
  const day = Number(match[3]);
  const dt = new Date(Date.UTC(year, month, day));
  return dt.toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
  });
}

export function fmtTimestamp(iso: string | null | undefined): string {
  if (!iso) return "\u2014";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toISOString().replace("T", " ").slice(0, 16) + " UTC";
}

export function shortHash(hash: string | null | undefined, len = 12): string {
  if (!hash) return "\u2014";
  return hash.length > len ? hash.slice(0, len) : hash;
}

const MODEL_LABELS: Record<string, string> = {
  ratings_logit: "Ratings Logit",
  meta_stack: "Meta Stack",
  neural: "Neural Net",
  gbdt: "GBDT",
  dixon_coles: "Dixon-Coles",
  climatology: "Climatology",
};

export function fmtModelName(model: string): string {
  return MODEL_LABELS[model] ?? model.replaceAll("_", " ");
}

const OBJECTIVE_LABELS: Record<string, string> = {
  title: "Title",
  top_k: "Top-K",
  top_k_alt: "Top-K Alt",
  top_half: "Top Half",
  relegation: "Relegation",
};

export function fmtObjective(obj: string): string {
  return OBJECTIVE_LABELS[obj] ?? obj.replaceAll("_", " ");
}

export const fmtProb = (n: number | null | undefined) => fmtNum(n, 3);
export const fmtPct = (n: number | null | undefined, digits = 1) =>
  n == null || !Number.isFinite(n) ? "\u2014" : `${(n * 100).toFixed(digits)}%`;
export const fmtRating = (n: number | null | undefined) => fmtNum(n, 1);
export const fmtGoals = (n: number | null | undefined) => fmtNum(n, 2);
export const fmtLeverage = (n: number | null | undefined) => fmtNum(n, 2);

export function asRecord(val: unknown): Record<string, unknown> | null {
  return val !== null && typeof val === "object" && !Array.isArray(val)
    ? (val as Record<string, unknown>)
    : null;
}

export function asNum(val: unknown): number | null {
  return typeof val === "number" && Number.isFinite(val) ? val : null;
}

export function asStr(val: unknown): string | null {
  return typeof val === "string" ? val : null;
}

export function asBool(val: unknown): boolean | null {
  return typeof val === "boolean" ? val : null;
}

function escapeCsvCell(value: unknown): string {
  if (value == null) return "";
  const str = String(value);
  if (/[",\n\r]/.test(str)) {
    return `"${str.replaceAll('"', '""')}"`;
  }
  return str;
}

export function downloadCsv(
  filename: string,
  rows: ReadonlyArray<Record<string, unknown>>
): void {
  if (rows.length === 0 || typeof window === "undefined") return;
  const headers = Object.keys(rows[0]);
  const lines = [
    headers.map(escapeCsvCell).join(","),
    ...rows.map((r) => headers.map((h) => escapeCsvCell(r[h])).join(",")),
  ];
  const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename.endsWith(".csv") ? filename : `${filename}.csv`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

export function downloadJson(filename: string, data: unknown): void {
  if (typeof window === "undefined") return;
  const blob = new Blob([JSON.stringify(data, null, 2)], {
    type: "application/json;charset=utf-8;",
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename.endsWith(".json") ? filename : `${filename}.json`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}