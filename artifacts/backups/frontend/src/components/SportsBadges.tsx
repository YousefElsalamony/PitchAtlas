"use client";
/* eslint-disable @next/next/no-img-element */

import { useState } from "react";
import { CLUB_BADGE_MAP, LEAGUE_BADGE_MAP } from "@/lib/badgeManifest";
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

export function resolveClubBadgeUrl(name: string): string | null {
  const k = normKey(name);
  if (CLUB_BADGE_MAP[k]) return CLUB_BADGE_MAP[k];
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
  size = 22,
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
        className={`inline-flex shrink-0 items-center justify-center overflow-hidden rounded-full bg-surface/80 p-[1.5px] ring-1 ring-border-subtle ${className}`}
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
      className={`inline-flex shrink-0 items-center justify-center rounded-full border border-border-strong bg-elevated font-mono font-bold text-text-primary ${className}`}
      style={{ width: size, height: size, fontSize: Math.max(8, Math.round(size * 0.38)) }}
      title={name}
    >
      {clubInitials(name)}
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
      className={`inline-flex shrink-0 items-center gap-1.5 rounded border border-border-subtle bg-elevated px-1.5 py-0.5 font-mono text-[10.5px] font-bold text-text-primary ${className}`}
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
