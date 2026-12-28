"use client";
/* eslint-disable @next/next/no-img-element */

import { useState } from "react";
import { CLUB_BADGE_MAP, LEAGUE_BADGE_MAP, NATION_BADGE_MAP } from "@/lib/badgeManifest";
import { getLeagueInfo } from "@/lib/leagueMeta";

export { getLeagueInfo };

function normKey(name: string): string {
  return name
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/&/g, " and ")
    .replace(/['.]/g, "")
    .replace(/[-/]/g, " ")
    .replace(/[^a-z0-9\s]/g, " ")
    .replace(/\s+/g, " ")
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
    .replace(/\b(fc|cf|ac|sc|afc|cd|ud|sd|rc|rcd|sv|tsv|vfl|vfb|fsv|bsc|fk|sk|nk|if|bk|ik|ff|club|riyadh|jeddah)\b/g, "")
    .replace(/\s+/g, " ")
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
  const parts = name.trim().split(/\s+/).filter(Boolean);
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
