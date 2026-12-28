"use client";
/* eslint-disable @next/next/no-img-element */

import { useState } from "react";

interface PlayerPortraitProps {
  name: string;
  src?: string | null;
  era?: "vintage" | "classic" | "modern" | string;
  tier?: string;
  size?: number;
  highlight?: boolean;
}

function getInitials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

export function PlayerPortrait({
  name,
  src,
  era = "modern",
  tier,
  size = 44,
  highlight = false,
}: PlayerPortraitProps) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const showImg = Boolean(src) && failedSrc !== src;
  const isVintage = era === "vintage";
  const isStudio = Boolean(src && src.includes("studio_365"));

  return (
    <div
      style={{ width: size, height: size }}
      title={tier ? `${name} · portrait source: ${tier}` : name}
      className={`relative shrink-0 overflow-hidden rounded-full ${isStudio ? "bg-white" : "bg-elevated"} ring-1 ${
        highlight ? "ring-text-primary/70" : "ring-border-subtle"
      }`}
    >
      {showImg ? (
        <img
          src={src!}
          alt={name}
          loading="lazy"
          onError={() => setFailedSrc(src ?? null)}
          className={`h-full w-full ${isStudio ? "object-contain object-bottom" : "object-cover object-top"} transition-transform duration-200 ${
            isVintage ? "grayscale contrast-110 sepia-[0.12]" : ""
          }`}
        />
      ) : (
        <div className="flex h-full w-full items-center justify-center bg-subtle font-mono text-xs font-bold text-text-secondary">
          {getInitials(name)}
        </div>
      )}
    </div>
  );
}
