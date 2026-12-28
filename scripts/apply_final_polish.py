from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FE = ROOT / "frontend"
SRC = FE / "src"
BAK = ROOT / "artifacts" / "backups"

backups: dict[Path, str] = {}

def backup(p: Path) -> None:
    if p.exists() and p not in backups:
        backups[p] = p.read_text(encoding="utf-8")
        dst = BAK / p.relative_to(ROOT)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists():
            shutil.copy2(p, dst)

def write_if_changed(p: Path, new_txt: str, label: str) -> bool:
    orig = p.read_text(encoding="utf-8")
    if new_txt == orig:
        print(f"  [SKIP] {label}: already clean")
        return False
    backup(p)
    p.write_text(new_txt, encoding="utf-8", newline="\n")
    print(f"  [OK]   {label}: updated")
    return True

# =============================================================================
# [1/9] SportsBadges.tsx (unclipped crests, aliases, local NationFlag, failedSrc state)
# =============================================================================
print("=== [1/9] SportsBadges.tsx ===")
sb_code = '''"use client";
/* eslint-disable @next/next/no-img-element */

import { useState } from "react";
import { CLUB_BADGE_MAP, LEAGUE_BADGE_MAP, NATION_BADGE_MAP } from "@/lib/badgeManifest";
import { getLeagueInfo } from "@/lib/leagueMeta";

export { getLeagueInfo };

function normKey(name: string): string {
  return name
    .normalize("NFKD")
    .replace(/[\\u0300-\\u036f]/g, "")
    .toLowerCase()
    .replace(/&/g, " and ")
    .replace(/['.]/g, "")
    .replace(/[-/]/g, " ")
    .replace(/[^a-z0-9\\s]/g, " ")
    .replace(/\\s+/g, " ")
    .trim();
}

const CLUB_ALIAS: Record<string, string> = {
  "paris sg": "paris saint germain",
  "psg": "paris saint germain",
  "man city": "manchester city",
  "man united": "manchester united",
  "man utd": "manchester united",
  "ath madrid": "atletico madrid",
  "atletico": "atletico madrid",
  "ath bilbao": "athletic club",
  "athletic bilbao": "athletic club",
  "betis": "real betis",
  "sociedad": "real sociedad",
  "espanol": "espanyol",
  "celta": "celta vigo",
  "vallecano": "rayo vallecano",
  "inter": "inter milan",
  "inter milano": "inter milan",
  "milan": "ac milan",
  "juve": "juventus",
  "roma": "as roma",
  "lazio": "ss lazio",
  "napoli": "ssc napoli",
  "wolves": "wolverhampton wanderers",
  "wolverhampton": "wolverhampton wanderers",
  "spurs": "tottenham hotspur",
  "tottenham": "tottenham hotspur",
  "nottm forest": "nottingham forest",
  "nott m forest": "nottingham forest",
  "sheffield utd": "sheffield united",
  "sheff utd": "sheffield united",
  "sheff wed": "sheffield wednesday",
  "west ham": "west ham united",
  "newcastle": "newcastle united",
  "brighton": "brighton and hove albion",
  "leicester": "leicester city",
  "leeds": "leeds united",
  "bayern": "bayern munich",
  "dortmund": "borussia dortmund",
  "leverkusen": "bayer leverkusen",
  "m gladbach": "borussia monchengladbach",
  "monchengladbach": "borussia monchengladbach",
  "gladbach": "borussia monchengladbach",
  "ein frankfurt": "eintracht frankfurt",
  "frankfurt": "eintracht frankfurt",
  "rb leipzig": "rb leipzig",
  "st etienne": "saint etienne",
  "st gilloise": "union saint gilloise",
  "union sg": "union saint gilloise",
  "olympiakos": "olympiacos",
  "besiktas": "besiktas jk",
  "al hilal riyadh": "al hilal",
  "al nassr fc riyadh": "al nassr",
  "al ahli jeddah": "al ahli",
  "al ittihad jeddah": "al ittihad",
  "al ahly sc": "al ahly",
  "zamalek sc": "zamalek",
  "pyramids fc": "pyramids",
  "psv": "psv eindhoven",
  "sporting": "sporting cp",
  "sporting lisbon": "sporting cp",
  "porto": "fc porto",
  "benfica": "sl benfica",
  "braga": "sc braga",
  "ajax": "ajax amsterdam",
  "feyenoord": "feyenoord rotterdam",
  "celtic": "celtic fc",
  "rangers": "rangers fc",
  "middlesboro": "middlesbrough",
};

const NATION_ALIAS: Record<string, string> = {
  "usa": "united states",
  "united states of america": "united states",
  "korea republic": "south korea",
  "republic of ireland": "ireland",
  "cote d ivoire": "ivory coast",
  "turkiye": "turkey",
  "czechia": "czech republic",
  "bosnia herzegovina": "bosnia and herzegovina",
  "ir iran": "iran",
  "holland": "netherlands",
  "uae": "united arab emirates",
  "ksa": "saudi arabia",
};

export function resolveClubBadgeUrl(name: string): string | null {
  if (!name) return null;
  const k = normKey(name);
  if (!k) return null;
  if (CLUB_BADGE_MAP[k]) return CLUB_BADGE_MAP[k];
  const alias = CLUB_ALIAS[k];
  if (alias && CLUB_BADGE_MAP[alias]) return CLUB_BADGE_MAP[alias];
  const stripped = k
    .replace(/\\b(fc|cf|ac|sc|afc|cd|ud|sd|rc|rcd|sv|tsv|vfl|vfb|fsv|bsc|fk|sk|nk|if|bk|ik|ff|club|riyadh|jeddah)\\b/g, "")
    .replace(/\\s+/g, " ")
    .trim();
  if (stripped && CLUB_BADGE_MAP[stripped]) return CLUB_BADGE_MAP[stripped];
  if (stripped && CLUB_ALIAS[stripped] && CLUB_BADGE_MAP[CLUB_ALIAS[stripped]]) {
    return CLUB_BADGE_MAP[CLUB_ALIAS[stripped]];
  }
  return null;
}

export function resolveNationBadgeUrl(name: string): string | null {
  if (!name) return null;
  const k = normKey(name);
  if (!k) return null;
  if (NATION_BADGE_MAP[k]) return NATION_BADGE_MAP[k];
  const alias = NATION_ALIAS[k];
  if (alias && NATION_BADGE_MAP[alias]) return NATION_BADGE_MAP[alias];
  return null;
}

export function resolveLeagueBadgeUrl(code: string): string | null {
  const k = (code || "").trim().toUpperCase();
  if (LEAGUE_BADGE_MAP[k]) return LEAGUE_BADGE_MAP[k];
  return null;
}

function clubInitials(name: string): string {
  const parts = name.trim().split(/\\s+/).filter(Boolean);
  if (parts.length === 0) return "FC";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
}

export function ClubCrest({
  name,
  size = 18,
  className = "",
}: {
  name: string;
  size?: number;
  className?: string;
}) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const src = resolveClubBadgeUrl(name);

  if (src && failedSrc !== src) {
    return (
      <span
        className={`inline-flex shrink-0 items-center justify-center ${className}`}
        style={{ width: size, height: size }}
        title={name}
      >
        <img
          src={src}
          alt={name}
          width={size}
          height={size}
          loading="lazy"
          decoding="async"
          onError={() => setFailedSrc(src)}
          className="h-full w-full object-contain"
        />
      </span>
    );
  }

  return (
    <span
      className={`inline-flex shrink-0 items-center justify-center rounded-md border border-border-subtle bg-elevated font-mono font-bold text-text-secondary ${className}`}
      style={{ width: size, height: size, fontSize: Math.max(7, Math.round(size * 0.4)) }}
      title={name}
    >
      {clubInitials(name)}
    </span>
  );
}

export function NationFlag({
  name,
  size = 18,
  className = "",
}: {
  name: string;
  size?: number;
  className?: string;
}) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const src = resolveNationBadgeUrl(name);
  const w = size;
  const h = Math.max(10, Math.round(size * 0.7));

  if (src && failedSrc !== src) {
    return (
      <span
        className={`inline-flex shrink-0 items-center justify-center overflow-hidden rounded-[2px] ring-1 ring-border-subtle/70 ${className}`}
        style={{ width: w, height: h }}
        title={name}
      >
        <img
          src={src}
          alt={name}
          width={w}
          height={h}
          loading="lazy"
          decoding="async"
          onError={() => setFailedSrc(src)}
          className="h-full w-full object-cover"
        />
      </span>
    );
  }

  return (
    <span
      className={`inline-flex shrink-0 items-center justify-center rounded-[2px] border border-border-subtle bg-elevated font-mono font-semibold text-text-muted ${className}`}
      style={{ width: w, height: h, fontSize: Math.max(6, Math.round(h * 0.55)) }}
      title={name}
    >
      {name.slice(0, 2).toUpperCase()}
    </span>
  );
}

export function LeagueBadge({
  code,
  compact = false,
  showName = false,
  className = "",
}: {
  code: string;
  compact?: boolean;
  showName?: boolean;
  className?: string;
}) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const info = getLeagueInfo(code);
  const src = resolveLeagueBadgeUrl(info.code);
  const imgSize = compact ? 15 : 18;

  return (
    <span
      className={`inline-flex shrink-0 items-center gap-1.5 rounded-md border border-border-subtle bg-elevated px-1.5 py-0.5 font-mono text-[10.5px] font-semibold text-text-primary ${className}`}
      title={`${info.name} (${info.country})`}
    >
      {src && failedSrc !== src ? (
        <img
          src={src}
          alt={info.name}
          width={imgSize}
          height={imgSize}
          loading="lazy"
          decoding="async"
          onError={() => setFailedSrc(src)}
          className="shrink-0 object-contain"
          style={{ width: imgSize, height: imgSize }}
        />
      ) : (
        <span className="h-1.5 w-1.5 rounded-full bg-text-primary" aria-hidden="true" />
      )}
      <span>{info.code}</span>
      {showName && <span className="font-sans font-medium text-text-secondary">{info.name}</span>}
    </span>
  );
}
'''
write_if_changed(SRC / "components" / "SportsBadges.tsx", sb_code, "SportsBadges.tsx")

# =============================================================================
# [2/9] report/page.tsx -> /report-figures/<file>
# =============================================================================
print("\n=== [2/9] report/page.tsx ===")
rp_path = SRC / "app" / "report" / "page.tsx"
rp_new = rp_path.read_text(encoding="utf-8")
rp_new = rp_new.replace(
    'url: item.startsWith("/") ? item : `/report/figures/${encodeURIComponent(item)}`,',
    'url: `/report-figures/${encodeURIComponent(cleanName)}`,',
)
rp_new = rp_new.replace(
    '''      const url =
        typeof f.url === "string"
          ? f.url
          : typeof f.path === "string"
            ? f.path
            : typeof f.filename === "string"
              ? `/report/figures/${encodeURIComponent(f.filename)}`
              : null;
      if (!url) return null;''',
    '''      const rawUrl =
        typeof f.url === "string"
          ? f.url
          : typeof f.path === "string"
            ? f.path
            : typeof f.filename === "string"
              ? f.filename
              : typeof f.file === "string"
                ? f.file
                : null;
      if (!rawUrl) return null;
      const figFile = rawUrl.split("?")[0].split("/").pop() ?? rawUrl;
      const url = `/report-figures/${encodeURIComponent(figFile)}`;''',
)
write_if_changed(rp_path, rp_new, "report/page.tsx")

# =============================================================================
# [3/9] ReportReader.tsx (safe resolveFigUrl, MD_COMPONENTS, lightbox, tight tables, table-cell badges)
# =============================================================================
print("\n=== [3/9] ReportReader.tsx ===")
rr_path = SRC / "components" / "ReportReader.tsx"
rr_new = rr_path.read_text(encoding="utf-8")

# Safe bypass of apiUrl() for local /report-figures/ static assets (no nested-paren regex risk)
if "resolveFigUrl" not in rr_new and "apiUrl(" in rr_new:
    imp_anchor = 'import { apiUrl } from "@/lib/config";'
    idx_imp = rr_new.find(imp_anchor)
    if idx_imp != -1:
        end_line = rr_new.find("\n", idx_imp)
        fig_helper = (
            '\n\nfunction resolveFigUrl(u: string): string {\n'
            '  return u.startsWith("/report-figures/") ? u : apiUrl(u);\n'
            '}'
        )
        rr_new = rr_new[:end_line] + fig_helper + rr_new[end_line:].replace("apiUrl(", "resolveFigUrl(")
        print(f"  Wrapped apiUrl() calls -> resolveFigUrl() ({rr_new.count('resolveFigUrl(') - 1} call(s))")

if "ClubCrest" not in rr_new:
    rr_new = rr_new.replace(
        'import remarkGfm from "remark-gfm";',
        'import remarkGfm from "remark-gfm";\nimport { ClubCrest, NationFlag, resolveClubBadgeUrl, resolveNationBadgeUrl } from "@/components/SportsBadges";',
        1,
    )

rr_new = rr_new.replace(
    'className="studio-table min-w-[560px]"',
    'className="studio-table w-full text-[11.5px]"',
)
rr_new = rr_new.replace(
    'className="rounded border border-border-subtle bg-subtle px-1.5 py-0.5 font-mono text-[12px] text-text-primary"',
    'className="rounded-md border border-border-subtle bg-subtle px-1.5 py-0.5 font-mono text-[12px] text-text-primary"',
)

helper_block = '''
const REPORT_ENTITY_STOPWORDS = new Set([
  "home", "away", "draw", "mean", "total", "normal", "final", "open",
  "title", "club", "team", "all", "yes", "no", "win", "loss", "rank",
  "points", "model", "metric", "stage", "split", "test", "train",
]);

function extractPlainText(node: unknown): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(extractPlainText).join("");
  if (node && typeof node === "object" && "props" in node) {
    const props = (node as { props?: { children?: unknown } }).props;
    return extractPlainText(props?.children);
  }
  return "";
}

function toPublicFigureUrl(rawSrc?: string): string {
  if (!rawSrc) return "";
  if (/^https?:\\/\\//i.test(rawSrc)) return rawSrc;
  const fname = rawSrc.split("?")[0].split("#")[0].split("/").pop() ?? rawSrc;
  return `/report-figures/${encodeURIComponent(fname)}`;
}
'''
if "toPublicFigureUrl" not in rr_new and "const MD_COMPONENTS: Components = {" in rr_new:
    rr_new = rr_new.replace("const MD_COMPONENTS: Components = {", helper_block + "\nconst MD_COMPONENTS: Components = {", 1)

rr_override = '''
  const figByFile = useMemo(() => {
    const m = new Map<string, ReportFigure>();
    for (const f of figures) {
      const fn = decodeURIComponent((f.url.split("?")[0].split("/").pop() ?? "").toLowerCase());
      if (fn) m.set(fn, f);
    }
    return m;
  }, [figures]);

  const resolvedComponents = useMemo<Components>(
    () => ({
      ...MD_COMPONENTS,
      img: ({ src, alt }) => {
        const rawSrc = typeof src === "string" ? src : "";
        const url = toPublicFigureUrl(rawSrc);
        const fn = decodeURIComponent((url.split("?")[0].split("/").pop() ?? "").toLowerCase());
        const matched = figByFile.get(fn);
        const figObj: ReportFigure = matched ?? {
          id: fn || url,
          title: typeof alt === "string" && alt.trim() ? alt.trim() : fn,
          url,
        };
        return (
          <span className="my-4 block">
            <button
              type="button"
              onClick={() => setLightbox(figObj)}
              className="group relative block w-full overflow-hidden rounded-xl border border-border-subtle bg-surface p-2 text-left transition hover:border-border-strong"
              title="Click to inspect full resolution"
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={url}
                alt={typeof alt === "string" ? alt : figObj.title}
                loading="lazy"
                decoding="async"
                className="mx-auto h-auto w-full max-w-4xl rounded-lg object-contain"
              />
              <span className="mt-1.5 flex items-center justify-between px-1 font-mono text-[10px] text-text-muted">
                <span>{figObj.title}</span>
                <span className="opacity-70 transition group-hover:opacity-100">Click to zoom</span>
              </span>
            </button>
          </span>
        );
      },
      th: ({ children }) => (
        <th className="px-2.5 py-2 text-left text-[10.5px] font-semibold uppercase tracking-wide text-text-muted">
          {children}
        </th>
      ),
      td: ({ children }) => {
        const raw = extractPlainText(children).replace(/\\([^)]*\\)/g, "").trim();
        const isSafeEntity =
          raw.length >= 3 &&
          raw.length <= 36 &&
          /[A-Za-z]/.test(raw) &&
          !/^[A-Z]{2,5}$/.test(raw) &&
          !REPORT_ENTITY_STOPWORDS.has(raw.toLowerCase()) &&
          /^[A-Za-zÀ-ÿ0-9.'\\-\\s&]+$/.test(raw);
        const clubUrl = isSafeEntity ? resolveClubBadgeUrl(raw) : null;
        const nationUrl = !clubUrl && isSafeEntity ? resolveNationBadgeUrl(raw) : null;
        return (
          <td className="border-t border-border-subtle px-2.5 py-1.5 align-middle text-[11.5px]">
            {clubUrl ? (
              <span className="inline-flex items-center gap-1.5">
                <ClubCrest name={raw} size={14} />
                <span>{children}</span>
              </span>
            ) : nationUrl ? (
              <span className="inline-flex items-center gap-1.5">
                <NationFlag name={raw} size={15} />
                <span>{children}</span>
              </span>
            ) : (
              children
            )}
          </td>
        );
      },
    }),
    [figByFile]
  );
'''
if "resolvedComponents" not in rr_new:
    idx_fn = rr_new.find("export default function ReportReader")
    idx_ret = rr_new.find("\n  return (", idx_fn)
    if idx_fn != -1 and idx_ret != -1:
        rr_new = rr_new[:idx_ret] + "\n" + rr_override + rr_new[idx_ret:]
        rr_new = rr_new.replace("components={MD_COMPONENTS}", "components={resolvedComponents}")

write_if_changed(rr_path, rr_new, "ReportReader.tsx")

# =============================================================================
# [4/9] simulation/live/[league]/page.tsx (base_points, strict TS predicate, no hollow circle)
# =============================================================================
print("\n=== [4/9] simulation/live/[league]/page.tsx ===")
ltp_path = SRC / "app" / "simulation" / "live" / "[league]" / "page.tsx"
ltp_new = ltp_path.read_text(encoding="utf-8")

if "LeagueBadge" not in ltp_new:
    ltp_new = ltp_new.replace(
        'import type { AtStakeFixture } from "@/components/LiveSimulationDesk";',
        'import type { AtStakeFixture } from "@/components/LiveSimulationDesk";\nimport { LeagueBadge } from "@/components/SportsBadges";',
        1,
    )

ltp_new = ltp_new.replace(
    '''  const table: ProjectedClubRow[] = rawRows
    .map((item) => {
      const r = asRecord(item);
      if (!r || typeof r.team !== "string") return null;
      return {
        team: r.team,
        current_points: asNum(r.current_points ?? r.points ?? r.pts),
        played: asNum(r.played ?? r.matches_played),
        expected_points: asNum(r.expected_points ?? r.exp_points ?? r.mean_points) ?? 0,
        title_prob: asNum(r.title_prob ?? r.p_title) ?? 0,
        top_k_prob: asNum(r.top_k_prob ?? r.top4_prob ?? r.europe_prob ?? r.p_top_k),
        relegation_prob: asNum(r.relegation_prob ?? r.p_relegation),
        expected_rank: asNum(r.expected_rank ?? r.mean_rank),
      };
    })
    .filter((x): x is ProjectedClubRow => x !== null);''',
    '''  const table: ProjectedClubRow[] = rawRows
    .map((item): ProjectedClubRow | null => {
      const r = asRecord(item);
      if (!r || typeof r.team !== "string") return null;
      return {
        team: r.team,
        current_points: asNum(r.base_points ?? r.current_points ?? r.points ?? r.pts),
        points_sd: asNum(r.points_sd),
        base_gd: asNum(r.base_gd),
        played: asNum(r.played ?? r.matches_played),
        expected_points: asNum(r.expected_points ?? r.exp_points ?? r.mean_points) ?? 0,
        title_prob: asNum(r.title_prob ?? r.p_title) ?? 0,
        top_k_prob: asNum(r.top_k_prob ?? r.top4_prob ?? r.europe_prob ?? r.p_top_k),
        relegation_prob: asNum(r.relegation_prob ?? r.p_relegation),
        expected_rank: asNum(r.expected_rank ?? r.mean_rank),
      };
    })
    .filter((x): x is ProjectedClubRow => x !== null);''',
)

ltp_new = ltp_new.replace(
    '''        actions={
          <div className="flex flex-wrap items-center gap-1 rounded-md border border-border-strong bg-surface p-1 font-mono text-[11px]">
            {allLiveCodes.map((c) => (
              <Link
                key={c}
                href={`/simulation/live/${c}`}
                aria-current={c === code ? "page" : undefined}
                className={`rounded px-2 py-1 font-semibold transition-colors ${
                  c === code
                    ? "bg-accent-emerald text-on-accent-emerald"
                    : "text-text-secondary hover:bg-elevated hover:text-text-primary"
                }`}
              >
                {c}
              </Link>
            ))}
          </div>
        }''',
    '''        actions={
          allLiveCodes.length > 0 ? (
            <div className="flex max-w-[540px] flex-wrap items-center justify-end gap-1 rounded-lg border border-border-subtle bg-surface p-1.5 font-mono text-[10.5px]">
              {allLiveCodes.map((c) => (
                <Link
                  key={c}
                  href={`/simulation/live/${c}`}
                  aria-current={c === code ? "page" : undefined}
                  className={`rounded-md px-1.5 py-0.5 font-semibold transition-colors ${
                    c === code
                      ? "bg-accent-emerald text-on-accent-emerald"
                      : "text-text-secondary hover:bg-elevated hover:text-text-primary"
                  }`}
                >
                  {c}
                </Link>
              ))}
            </div>
          ) : (
            <LeagueBadge code={code} showName />
          )
        }''',
)
write_if_changed(ltp_path, ltp_new, "simulation/live/[league]/page.tsx")

# =============================================================================
# [5/9] LeagueTwinDesk.tsx (ClubCrest, rounded Emerald/Crimson/Slate bars, ±1 SD tooltip)
# =============================================================================
print("\n=== [5/9] LeagueTwinDesk.tsx ===")
ltd_path = SRC / "components" / "LeagueTwinDesk.tsx"
ltd_new = ltd_path.read_text(encoding="utf-8")

if "ClubCrest" not in ltd_new:
    ltd_new = ltd_new.replace(
        'import { fmtObjectiveLabel, type AtStakeFixture } from "@/components/LiveSimulationDesk";',
        'import { fmtObjectiveLabel, type AtStakeFixture } from "@/components/LiveSimulationDesk";\nimport { ClubCrest } from "@/components/SportsBadges";',
        1,
    )

if "points_sd?:" not in ltd_new:
    ltd_new = ltd_new.replace(
        "  expected_points: number;\n",
        "  expected_points: number;\n  points_sd?: number | null;\n  base_gd?: number | null;\n",
        1,
    )

ltd_new = ltd_new.replace(
    '''            itemStyle: {
              color:
                r.title_prob >= 0.15
                  ? chartTheme.colors.emerald
                  : (r.relegation_prob ?? 0) >= 0.25
                    ? chartTheme.colors.crimson
                    : chartTheme.muted,
            },''',
    '''            itemStyle: {
              borderRadius: [0, 4, 4, 0],
              color:
                r.title_prob >= 0.15
                  ? "#10b981"
                  : (r.relegation_prob ?? 0) >= 0.25
                    ? "#e11d48"
                    : "#64748b",
            },''',
)

ltd_new = ltd_new.replace(
    "<div>Expected Pts: <strong>${fmtNum(r.expected_points, 1)}</strong></div>",
    "<div>Current Pts: <strong>${r.current_points != null ? fmtInt(r.current_points) : '-'}</strong></div>\n            <div>Expected Pts: <strong>${fmtNum(r.expected_points, 1)}${r.points_sd != null ? ` ± ${fmtNum(r.points_sd, 1)}` : ''}</strong></div>",
    1,
)

ltd_new = ltd_new.replace(
    '<td className="sticky-col font-semibold text-text-primary">{r.team}</td>',
    '<td className="sticky-col font-semibold text-text-primary"><span className="inline-flex items-center gap-2"><ClubCrest name={r.team} size={18} /><span className="truncate">{r.team}</span></span></td>',
)

ltd_new = ltd_new.replace(
    'className="h-full rounded-full bg-text-primary"',
    'className={`h-full rounded-full ${r.title_prob >= 0.15 ? "bg-emerald-500" : "bg-text-primary"}`}',
)

ltd_new = ltd_new.replace(
    '''                        <span className="font-medium">{m.home_team}</span>{" "}
                        <span className="text-text-muted">vs</span>{" "}
                        <span className="font-medium">{m.away_team}</span>''',
    '''                        <span className="inline-flex flex-wrap items-center gap-1.5"><span className="inline-flex items-center gap-1.5 font-medium"><ClubCrest name={m.home_team} size={16} /><span>{m.home_team}</span></span><span className="font-mono text-[10px] uppercase text-text-muted">vs</span><span className="inline-flex items-center gap-1.5 font-medium"><ClubCrest name={m.away_team} size={16} /><span>{m.away_team}</span></span></span>''',
)

ltd_new = ltd_new.replace(
    '<td className="font-semibold text-text-primary">{m.focus_team}</td>',
    '<td className="font-semibold text-text-primary"><span className="inline-flex items-center gap-1.5"><ClubCrest name={m.focus_team} size={16} /><span>{m.focus_team}</span></span></td>',
)

ltd_new = ltd_new.replace("rounded border border-border-subtle", "rounded-md border border-border-subtle")
write_if_changed(ltd_path, ltd_new, "LeagueTwinDesk.tsx")

# =============================================================================
# [6/9] DataTableChartDesk.tsx (exact line 338 replacement)
# =============================================================================
print("\n=== [6/9] DataTableChartDesk.tsx ===")
dt_path = SRC / "components" / "DataTableChartDesk.tsx"
dt_new = dt_path.read_text(encoding="utf-8")

if "ClubCrest" not in dt_new:
    dt_new = dt_new.replace(
        'import { downloadCsv, downloadJson, fmtNum } from "@/lib/format";',
        'import { downloadCsv, downloadJson, fmtNum } from "@/lib/format";\nimport { ClubCrest, LeagueBadge, NationFlag } from "@/components/SportsBadges";',
        1,
    )

dt_helper = '''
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
'''
if "renderEntityCell" not in dt_new:
    dt_new = dt_new.replace("export default function DataTableChartDesk", dt_helper + "\nexport default function DataTableChartDesk", 1)

old_td = "                        >\n                          {formatCell(raw, col.format)}\n                        </td>"
new_td = "                        >\n                          {renderEntityCell(col.key, raw, formatCell(raw, col.format))}\n                        </td>"
if old_td in dt_new:
    dt_new = dt_new.replace(old_td, new_td, 1)
    write_if_changed(dt_path, dt_new, "DataTableChartDesk.tsx")
else:
    print("  [WARN] Exact L338 td snippet not found — skipped safely")

# =============================================================================
# [7/9] LiveSimulationDesk.tsx (LeagueBadge + ClubCrest inside At-Stake table)
# =============================================================================
print("\n=== [7/9] LiveSimulationDesk.tsx ===")
lsd_path = SRC / "components" / "LiveSimulationDesk.tsx"
lsd_new = lsd_path.read_text(encoding="utf-8")

if "ClubCrest" not in lsd_new:
    lsd_new = lsd_new.replace(
        'import ChartCard from "@/components/ChartCard";',
        'import ChartCard from "@/components/ChartCard";\nimport { ClubCrest, LeagueBadge } from "@/components/SportsBadges";',
        1,
    )

lsd_new = lsd_new.replace(
    '''                        <Link
                          href={`/simulation/live/${m.league_code}`}
                          className="font-mono text-xs font-semibold text-text-primary hover:text-accent-emerald"
                        >
                          {m.league_code}
                        </Link>''',
    '''                        <Link href={`/simulation/live/${m.league_code}`} className="inline-flex items-center transition hover:opacity-80">
                          <LeagueBadge code={m.league_code} compact />
                        </Link>''',
)
if "<LeagueBadge" not in lsd_new:
    lsd_new = re.sub(
        r"(\{m\.league_code\}\s*\n\s*</Link>)",
        "<LeagueBadge code={m.league_code} compact />\n                        </Link>",
        lsd_new,
        count=1,
    )

lsd_new = lsd_new.replace(
    '''                        <span className="font-medium">{m.home_team}</span>{" "}
                        <span className="text-text-muted">vs</span>{" "}
                        <span className="font-medium">{m.away_team}</span>''',
    '''                        <span className="inline-flex flex-wrap items-center gap-1.5"><span className="inline-flex items-center gap-1.5 font-medium"><ClubCrest name={m.home_team} size={16} /><span>{m.home_team}</span></span><span className="font-mono text-[10px] uppercase text-text-muted">vs</span><span className="inline-flex items-center gap-1.5 font-medium"><ClubCrest name={m.away_team} size={16} /><span>{m.away_team}</span></span></span>''',
)
lsd_new = lsd_new.replace(
    '<td className="font-semibold text-text-primary">{m.focus_team}</td>',
    '<td className="font-semibold text-text-primary"><span className="inline-flex items-center gap-1.5"><ClubCrest name={m.focus_team} size={16} /><span>{m.focus_team}</span></span></td>',
)
write_if_changed(lsd_path, lsd_new, "LiveSimulationDesk.tsx")

# =============================================================================
# [8/9] LeaguesDixonLab.tsx + InternationalClient.tsx + ObservatoryQuantDock.tsx
# =============================================================================
print("\n=== [8/9] LeaguesDixonLab.tsx + InternationalClient.tsx + ObservatoryQuantDock.tsx ===")
ldl_path = SRC / "components" / "LeaguesDixonLab.tsx"
ldl_new = ldl_path.read_text(encoding="utf-8")
if "LeagueBadge" not in ldl_new:
    if '"use client";' in ldl_new:
        ldl_new = ldl_new.replace(
            '"use client";',
            '"use client";\n\nimport { LeagueBadge, NationFlag } from "@/components/SportsBadges";',
            1,
        )
    else:
        ldl_new = 'import { LeagueBadge, NationFlag } from "@/components/SportsBadges";\n' + ldl_new

ldl_new = re.sub(
    r"(\{r\.country\}\s*&middot;\s*T\{info\?\.tier\s*\?\?\s*1\})",
    r'<span className="inline-flex items-center gap-1.5"><NationFlag name={r.country} size={13} /><span>{r.country}</span></span> &middot; T{info?.tier ?? 1}',
    ldl_new,
    count=1,
)
ldl_lines = ldl_new.splitlines()
for idx in range(498, min(len(ldl_lines), 515)):
    if ldl_lines[idx].strip() == "{r.league_code}":
        prev_ln = ldl_lines[idx - 1] if idx > 0 else ""
        if "border" not in prev_ln and "bg-elevated" not in prev_ln:
            ldl_lines[idx] = '                            <LeagueBadge code={r.league_code} compact />'
        else:
            print(f"  [NOTE] LeaguesDixonLab L{idx+1} already wrapped — inspect L502-514:")
            for k in range(501, min(len(ldl_lines), 514)):
                print(f"    {k+1:3d}: {ldl_lines[k][:140]}")
        break
ldl_new = "\n".join(ldl_lines) + ("\n" if ldl_new.endswith("\n") else "")
write_if_changed(ldl_path, ldl_new, "LeaguesDixonLab.tsx")

ic_path = SRC / "components" / "InternationalClient.tsx"
ic_new = ic_path.read_text(encoding="utf-8")
if "resolveNationBadgeUrl" not in ic_new:
    if '"use client";' in ic_new:
        ic_new = ic_new.replace(
            '"use client";',
            '"use client";\n\nimport { NationFlag, resolveNationBadgeUrl } from "@/components/SportsBadges";',
            1,
        )
    else:
        ic_new = 'import { NationFlag, resolveNationBadgeUrl } from "@/components/SportsBadges";\n' + ic_new

ic_new = ic_new.replace(
    '''function nationFlag(name: string): string | null {
  const code = NATION_ISO2[name];
  return code ? `https://flagcdn.com/w40/${code}.png` : null;
}''',
    '''function nationFlag(name: string): string | null {
  const local = resolveNationBadgeUrl(name);
  if (local) return local;
  const code = NATION_ISO2[name];
  return code ? `https://flagcdn.com/w40/${code}.png` : null;
}''',
)
ic_new = ic_new.replace(
    '<div className="text-[10px] text-text-muted">{rowA.team} Win</div>',
    '<div className="inline-flex items-center gap-1.5 text-[10px] text-text-muted"><NationFlag name={rowA.team} size={14} /><span>{rowA.team} Win</span></div>',
)
ic_new = ic_new.replace(
    '<div className="text-[10px] text-text-muted">{rowB.team} Win</div>',
    '<div className="inline-flex items-center gap-1.5 text-[10px] text-text-muted"><NationFlag name={rowB.team} size={14} /><span>{rowB.team} Win</span></div>',
)
write_if_changed(ic_path, ic_new, "InternationalClient.tsx")

oqd_path = SRC / "components" / "ObservatoryQuantDock.tsx"
if oqd_path.exists():
    write_if_changed(oqd_path, oqd_path.read_text(encoding="utf-8").replace("rounded-sm", "rounded-md"), "ObservatoryQuantDock.tsx")

# =============================================================================
# [9/9] TypeScript verification + auto-rollback on error
# =============================================================================
print("\n=== [9/9] TypeScript verification ===")
npx = shutil.which("npx") or shutil.which("npx.cmd")
if npx:
    tsc = subprocess.run([npx, "tsc", "--noEmit"], cwd=str(FE), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if tsc.returncode == 0:
        print("  [OK] npx tsc --noEmit passed (0 errors)")
    else:
        print("  [ERR] tsc failed — reverting ALL modified TS/TSX files!")
        print((tsc.stdout + tsc.stderr)[:1800])
        for p, orig in backups.items():
            p.write_text(orig, encoding="utf-8")
else:
    print("  [WARN] npx not found")