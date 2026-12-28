from __future__ import annotations

import json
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
        print(f"  [SKIP] {label}: no change")
        return False
    backup(p)
    p.write_text(new_txt, encoding="utf-8", newline="\n")
    print(f"  [OK]   {label}: updated")
    return True

# =============================================================================
# [1/7] Upgrade SportsBadges.tsx (unclipped crests + aliases + local NationFlag)
# =============================================================================
print("=== [1/7] Upgrading SportsBadges.tsx (unclipped crests, aliases, NationFlag) ===")
sb_path = SRC / "components" / "SportsBadges.tsx"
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
  "england": "england",
  "scotland": "scotland",
  "wales": "wales",
  "northern ireland": "northern ireland",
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
  const [failed, setFailed] = useState(false);
  const src = resolveClubBadgeUrl(name);

  if (src && !failed) {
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
          onError={() => setFailed(true)}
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
  const [failed, setFailed] = useState(false);
  const src = resolveNationBadgeUrl(name);
  const w = size;
  const h = Math.max(10, Math.round(size * 0.7));

  if (src && !failed) {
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
          onError={() => setFailed(true)}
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
  const [failed, setFailed] = useState(false);
  const info = getLeagueInfo(code);
  const src = resolveLeagueBadgeUrl(info.code);
  const imgSize = compact ? 15 : 18;

  return (
    <span
      className={`inline-flex shrink-0 items-center gap-1.5 rounded-md border border-border-subtle bg-elevated px-1.5 py-0.5 font-mono text-[10.5px] font-semibold text-text-primary ${className}`}
      title={`${info.name} (${info.country})`}
    >
      {src && !failed ? (
        <img
          src={src}
          alt={info.name}
          width={imgSize}
          height={imgSize}
          loading="lazy"
          decoding="async"
          onError={() => setFailed(true)}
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
write_if_changed(sb_path, sb_code, "SportsBadges.tsx")

# =============================================================================
# [2/7] Fix report/page.tsx URLs -> /report-figures/...
# =============================================================================
print("\n=== [2/7] Fixing report/page.tsx figure URLs -> /report-figures/... ===")
rp_path = SRC / "app" / "report" / "page.tsx"
rp_txt = rp_path.read_text(encoding="utf-8")
rp_new = rp_txt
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
# [3/7] Upgrade ReportReader.tsx (rewrite inline img URLs, lightbox, tight tables, exact table-cell badges)
# =============================================================================
print("\n=== [3/7] Inspecting & upgrading ReportReader.tsx ===")
rr_path = SRC / "components" / "ReportReader.tsx"
rr_txt = rr_path.read_text(encoding="utf-8")
rr_lines = rr_txt.splitlines()
# Print markdownComponents block (lines 1-92) so we verify exact patch
rr_new = rr_txt

# Check imports
if "ClubCrest" not in rr_new:
    rr_new = rr_new.replace(
        'import remarkGfm from "remark-gfm";',
        'import remarkGfm from "remark-gfm";\nimport { ClubCrest, NationFlag, resolveClubBadgeUrl, resolveNationBadgeUrl } from "@/components/SportsBadges";',
        1,
    )

# Replace table min-w-[560px] with tight non-overflowing table wrapper
rr_new = rr_new.replace(
    'className="studio-table min-w-[560px]"',
    'className="studio-table w-full text-[11.5px]"',
)

# Print lines 14-88 and 245-340 for diagnostic visibility if custom img patch needs exact match
m_comp = re.search(r"const (?:markdownComponents|mdComponents)\s*:\s*Components\s*=\s*\{", rr_new)
if m_comp:
    # Add text extraction helper + inline img + td badge support right before ReportReader
    helper_block = '''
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
    if "toPublicFigureUrl" not in rr_new:
        rr_new = rr_new.replace(m_comp.group(0), helper_block + "\n" + m_comp.group(0), 1)

    # Inject img & td handlers inside mdComponents (only if not already defined)
    comp_match_name = m_comp.group(0).split()[1].rstrip(":")
    # Add factory-based override inside ReportReader right before `return (`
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
      ...''' + comp_match_name + ''',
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
      td: ({ children }) => {
        const raw = extractPlainText(children).replace(/\\([^)]*\\)/g, "").trim();
        const isSafeEntity = raw.length >= 3 && raw.length <= 36 && /^[A-Za-zÀ-ÿ0-9.'\\-\\s&]+$/.test(raw);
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
    if "resolvedComponents" not in rr_new and "  return (" in rr_new:
        # Replace ONLY inside ReportReader (before the return)
        idx_fn = rr_new.find("export default function ReportReader")
        idx_ret = rr_new.find("\n  return (", idx_fn)
        if idx_fn != -1 and idx_ret != -1:
            rr_new = rr_new[:idx_ret] + "\n" + rr_override + rr_new[idx_ret:]
            rr_new = rr_new.replace(f"components={{{comp_match_name}}}", "components={resolvedComponents}")
            # Also tighten figures gallery img rounded-lg -> rounded-xl container
            rr_new = rr_new.replace("rounded-xl", "rounded-xl")
            write_if_changed(rr_path, rr_new, "ReportReader.tsx")
    else:
        print("  [SKIP] ReportReader.tsx already upgraded or missing return anchor")
else:
    print("  [WARN] ReportReader.tsx mdComponents name not found — printing lines 1-80:")
    for i, ln in enumerate(rr_lines[:80], 1):
        print(f"    {i:3d}: {ln[:145]}")

# =============================================================================
# [4/7] Fix simulation/live/[league]/page.tsx (base_points, points_sd, base_gd + print tail)
# =============================================================================
print("\n=== [4/7] Fixing simulation/live/[league]/page.tsx (base_points + inspecting stray circle) ===")
ltp_path = SRC / "app" / "simulation" / "live" / "[league]" / "page.tsx"
ltp_txt = ltp_path.read_text(encoding="utf-8")
ltp_lines = ltp_txt.splitlines()
print("  Tail lines 125-202:")
for i in range(124, len(ltp_lines)):
    print(f"    {i+1:3d}: {ltp_lines[i][:145]}")

ltp_new = ltp_txt
ltp_new = ltp_new.replace(
    "current_points: asNum(r.current_points ?? r.points ?? r.pts),",
    "current_points: asNum(r.base_points ?? r.current_points ?? r.points ?? r.pts),\n        points_sd: asNum(r.points_sd),\n        base_gd: asNum(r.base_gd),",
)
# Wire LeagueBadge in header if LeagueBadge not used yet
write_if_changed(ltp_path, ltp_new, "simulation/live/[league]/page.tsx")

# =============================================================================
# [5/7] Upgrade LeagueTwinDesk.tsx (ClubCrest, Emerald/Crimson rounded bars, ±1 SD tooltip)
# =============================================================================
print("\n=== [5/7] Upgrading LeagueTwinDesk.tsx (ClubCrest + rounded Emerald/Crimson ladder + ±1 SD) ===")
ltd_path = SRC / "components" / "LeagueTwinDesk.tsx"
ltd_txt = ltd_path.read_text(encoding="utf-8")
ltd_new = ltd_txt

if "ClubCrest" not in ltd_new:
    ltd_new = ltd_new.replace(
        'import { fmtObjectiveLabel, type AtStakeFixture } from "@/components/LiveSimulationDesk";',
        'import { fmtObjectiveLabel, type AtStakeFixture } from "@/components/LiveSimulationDesk";\nimport { ClubCrest } from "@/components/SportsBadges";',
        1,
    )

# Add optional points_sd & base_gd to ProjectedClubRow
ltd_new = ltd_new.replace(
    "  expected_points: number;\n",
    "  expected_points: number;\n  points_sd?: number | null;\n  base_gd?: number | null;\n",
    1,
)

# Force explicit semantic Emerald / Crimson / Slate colors + rounded caps [0, 4, 4, 0]
old_color_block = '''            itemStyle: {
              color:
                r.title_prob >= 0.15
                  ? chartTheme.colors.emerald
                  : (r.relegation_prob ?? 0) >= 0.25
                    ? chartTheme.colors.crimson
                    : chartTheme.muted,
            },'''
new_color_block = '''            itemStyle: {
              borderRadius: [0, 4, 4, 0],
              color:
                r.title_prob >= 0.15
                  ? "#10b981"
                  : (r.relegation_prob ?? 0) >= 0.25
                    ? "#e11d48"
                    : "#64748b",
            },'''
if old_color_block in ltd_new:
    ltd_new = ltd_new.replace(old_color_block, new_color_block, 1)

# Enrich ladder tooltip with Current Pts & ±1 SD
ltd_new = ltd_new.replace(
    "<div>Expected Pts: <strong>${fmtNum(r.expected_points, 1)}</strong></div>",
    "<div>Current Pts: <strong>${r.current_points != null ? fmtInt(r.current_points) : '-'}</strong></div>\n            <div>Expected Pts: <strong>${fmtNum(r.expected_points, 1)}${r.points_sd != null ? ` ± ${fmtNum(r.points_sd, 1)}` : ''}</strong></div>",
    1,
)

# Add ClubCrest inside Projected Final Standings table
ltd_new = ltd_new.replace(
    '<td className="sticky-col font-semibold text-text-primary">{r.team}</td>',
    '<td className="sticky-col font-semibold text-text-primary"><span className="inline-flex items-center gap-2"><ClubCrest name={r.team} size={18} /><span className="truncate">{r.team}</span></span></td>',
)

# Color TITLE % progress bar emerald for >= 15% contenders
ltd_new = ltd_new.replace(
    'className="h-full rounded-full bg-text-primary"',
    'className={`h-full rounded-full ${r.title_prob >= 0.15 ? "bg-emerald-500" : "bg-text-primary"}`}',
)

# Add ClubCrest inside At-Stake table
ltd_new = ltd_new.replace(
    '<span className="font-medium">{m.home_team}</span>{" "}\n                        <span className="text-text-muted">vs</span>{" "}\n                        <span className="font-medium">{m.away_team}</span>',
    '<span className="inline-flex flex-wrap items-center gap-1.5"><span className="inline-flex items-center gap-1.5 font-medium"><ClubCrest name={m.home_team} size={16} /><span>{m.home_team}</span></span><span className="text-[10px] font-mono uppercase text-text-muted">vs</span><span className="inline-flex items-center gap-1.5 font-medium"><ClubCrest name={m.away_team} size={16} /><span>{m.away_team}</span></span></span>',
)
ltd_new = ltd_new.replace(
    '<td className="font-semibold text-text-primary">{m.focus_team}</td>',
    '<td className="font-semibold text-text-primary"><span className="inline-flex items-center gap-1.5"><ClubCrest name={m.focus_team} size={16} /><span>{m.focus_team}</span></span></td>',
)

# Standardize badge pill radius inside table
ltd_new = ltd_new.replace("rounded border border-border-subtle", "rounded-md border border-border-subtle")
write_if_changed(ltd_path, ltd_new, "LeagueTwinDesk.tsx")

# =============================================================================
# [6/7] Wire global badges into DataTableChartDesk + ObservatoryQuantDock radius
#       + dump exact table JSX of LiveSimulationDesk, LeaguesDixonLab, InternationalClient
# =============================================================================
print("\n=== [6/7] Auto-wiring badges in DataTableChartDesk.tsx + radii polish ===")
dt_path = SRC / "components" / "DataTableChartDesk.tsx"
dt_txt = dt_path.read_text(encoding="utf-8")
dt_new = dt_txt
if "ClubCrest" not in dt_new:
    dt_new = dt_new.replace(
        'import { downloadCsv, downloadJson, fmtNum } from "@/lib/format";',
        'import { downloadCsv, downloadJson, fmtNum } from "@/lib/format";\nimport { ClubCrest, LeagueBadge, NationFlag } from "@/components/SportsBadges";',
        1,
    )

# Inject smart entity cell helper right before export default function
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

# Find exact cell output expression in DataTableChartDesk around L332-345
dt_lines = dt_txt.splitlines()
print("  DataTableChartDesk L320-346:")
for i in range(319, min(len(dt_lines), 346)):
    print(f"    {i+1:3d}: {dt_lines[i][:145]}")

# Safe replacement of `{formatted}` or `{text}` inside <td>
dt_new, n_cell = re.subn(
    r'(\{col\.format === "text" \? [\s\S]*?:\s*[^}]+\})|(\{formatted\})',
    lambda m: "{renderEntityCell(col.key, raw, formatted)}" if m.group(2) else m.group(0),
    dt_new,
    count=1,
)
if n_cell == 0 and "{display}" in dt_new:
    dt_new = dt_new.replace("{display}", "{renderEntityCell(col.key, raw, display)}", 1)
elif n_cell == 0 and "{formatCell(raw, col.format)}" in dt_new:
    dt_new = dt_new.replace("{formatCell(raw, col.format)}", "{renderEntityCell(col.key, raw, formatCell(raw, col.format))}", 1)
if "renderEntityCell(" in dt_new:
    write_if_changed(dt_path, dt_new, "DataTableChartDesk.tsx")
else:
    print("  [NOTE] DataTableChartDesk cell JSX didn't match — inspect L320-346 above")

# ObservatoryQuantDock rounded-sm -> rounded-md
oqd_path = SRC / "components" / "ObservatoryQuantDock.tsx"
if oqd_path.exists():
    write_if_changed(oqd_path, oqd_path.read_text(encoding="utf-8").replace("rounded-sm", "rounded-md"), "ObservatoryQuantDock.tsx")

# Print exact table body slices for LiveSimulationDesk, LeaguesDixonLab, InternationalClient so next single pass wires them cleanly!
for rel, lo, hi in [
    ("frontend/src/components/LiveSimulationDesk.tsx", 270, 416),
    ("frontend/src/components/LeaguesDixonLab.tsx", 430, 560),
    ("frontend/src/components/InternationalClient.tsx", 200, 390),
]:
    p = ROOT / rel
    if not p.exists():
        continue
    ls = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    print(f"\n  --- {rel} ({len(ls)}L) [table slice {lo}-{min(hi, len(ls))}] ---")
    for i in range(max(0, lo - 1), min(len(ls), hi)):
        if any(k in ls[i] for k in ("<td", "<th", "flag", "team", "favourite", "league_code", "country", "img", "winner", "runner_up", "<select", "rounded-")):
            print(f"    {i+1:3d}: {ls[i][:145]}")

# Check chartTheme.ts colors
ct_path = SRC / "lib" / "chartTheme.ts"
if ct_path.exists():
    print("\n  --- chartTheme.ts (key colors) ---")
    for i, ln in enumerate(ct_path.read_text(encoding="utf-8", errors="ignore").splitlines()[:80], 1):
        if any(k in ln for k in ("emerald", "crimson", "sky", "amber", "muted", "text", "accent", "#")):
            print(f"    {i:3d}: {ln[:140]}")

# =============================================================================
# [7/7] TypeScript verification + auto-rollback on error
# =============================================================================
print("\n=== [7/7] TypeScript verification ===")
npx = shutil.which("npx") or shutil.which("npx.cmd")
if npx:
    tsc = subprocess.run([npx, "tsc", "--noEmit"], cwd=str(FE), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if tsc.returncode == 0:
        print("  [OK] npx tsc --noEmit passed (0 errors)")
    else:
        print("  [ERR] tsc failed — reverting ALL modified TS/TSX files!")
        print((tsc.stdout + tsc.stderr)[:1500])
        for p, orig in backups.items():
            p.write_text(orig, encoding="utf-8")
else:
    print("  [WARN] npx not found")