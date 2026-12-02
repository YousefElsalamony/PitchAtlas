import type { SubTab } from "@/components/StudioUI";

export function researchTabs(activePath: string): SubTab[] {
  const items = [
    { label: "Overview", href: "/research" },
    { label: "Home Advantage", href: "/research/home-advantage" },
    { label: "COVID-19", href: "/research/covid" },
    { label: "VAR & 5 Subs", href: "/research/rules" },
    { label: "Referee Bias", href: "/research/referee" },
    { label: "Promotion Shock", href: "/research/promotion" },
  ];
  return items.map((i) => ({ ...i, active: i.href === activePath }));
}