import { apiGet } from "@/lib/api";
import { asRecord } from "@/lib/format";

export async function fetchFirstJson(paths: string[]): Promise<unknown | null> {
  for (const p of paths) {
    try {
      return await apiGet<unknown>(p);
    } catch {
      // try next path
    }
  }
  return null;
}

export function extractRows(
  payload: unknown,
  preferredKeys: string[] = []
): Array<Record<string, unknown>> {
  if (Array.isArray(payload)) {
    return payload
      .map((item) => asRecord(item))
      .filter((r): r is Record<string, unknown> => r !== null);
  }
  const rec = asRecord(payload);
  if (!rec) return [];

  for (const k of [
    ...preferredKeys,
    "rows",
    "items",
    "data",
    "results",
    "leagues",
    "seasons",
    "scenarios",
    "referees",
    "events",
    "table",
  ]) {
    const val = rec[k];
    if (Array.isArray(val)) {
      return val
        .map((item) => asRecord(item))
        .filter((r): r is Record<string, unknown> => r !== null);
    }
  }
  return [];
}

export function inferColumns(rows: Array<Record<string, unknown>>, maxCols = 9) {
  if (rows.length === 0) return [];
  const keys = Object.keys(rows[0]).slice(0, maxCols);
  return keys.map((key) => {
    const sample = rows.find((r) => r[key] != null)?.[key];
    const isNum = typeof sample === "number";
    const lower = key.toLowerCase();
    const isPct = lower.includes("pct") || lower.includes("prob") || lower.includes("rate") || lower.includes("share");
    const isPval = lower.includes("p_val") || lower === "p" || lower.includes("fdr");
    const isSigned = lower.includes("diff") || lower.includes("delta") || lower.includes("slope") || lower.includes("coef") || lower.includes("effect") || lower.includes("drop") || lower.includes("bias");
    const isInt = lower.startsWith("n_") || lower.includes("matches") || lower.includes("count") || lower === "rank" || lower === "tier";

    const format = !isNum
      ? ("text" as const)
      : isPval
        ? ("pval" as const)
        : isPct
          ? ("pct" as const)
          : isInt
            ? ("int" as const)
            : isSigned
              ? ("signed3" as const)
              : ("dec3" as const);

    const label = key
      .replace(/_/g, " ")
      .replace(/\bhfa\b/gi, "HFA")
      .replace(/\brps\b/gi, "RPS")
      .replace(/\bci\b/gi, "CI")
      .replace(/\bppg\b/gi, "PPG")
      .replace(/\beb\b/gi, "EB")
      .replace(/\b\w/g, (c) => c.toUpperCase());

    return {
      key,
      label,
      align: isNum ? ("right" as const) : ("left" as const),
      format,
      highlightSign: isSigned,
    };
  });
}