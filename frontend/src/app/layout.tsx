import type { Metadata } from "next";

import "./globals.css";
import SiteHeader from "@/components/SiteHeader";
import SiteFooter from "@/components/SiteFooter";
import { ThemeProvider } from "@/components/ThemeProvider";
import CommandPalette from "@/components/CommandPalette";
import AuditDrawer from "@/components/AuditDrawer";

const instrumentSans = { variable: "", className: "" };

const ibmPlexSans = { variable: "", className: "" };

const ibmPlexMono = { variable: "", className: "" };

export const metadata: Metadata = {
  title: "PitchAtlas — Probabilistic Football Digital Twin",
  description:
    "Pure-football dynamic ratings, leak-free walk-forward model arena, live 2026/27 season simulations, and causal sports-science studies.",
};

const THEME_INIT_SCRIPT = `(function(){try{var s=localStorage.getItem('pitchatlas-theme');var t=(s==='light')?'light':'dark';document.documentElement.dataset.theme=t;document.documentElement.style.colorScheme=t;}catch(e){document.documentElement.dataset.theme='dark';}})();`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html
      lang="en"
      data-theme="dark"
      suppressHydrationWarning
      className={`${instrumentSans.variable} ${ibmPlexSans.variable} ${ibmPlexMono.variable}`}
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body className="flex min-h-screen flex-col bg-canvas font-sans text-text-primary antialiased">
        <ThemeProvider>
          <a
            href="#main-content"
            className="sr-only z-[100] rounded-md bg-accent-emerald px-4 py-2 font-semibold text-on-accent-emerald focus:not-sr-only focus:fixed focus:left-4 focus:top-4"
          >
            Skip to main content
          </a>
          <SiteHeader />
          <CommandPalette />
          <AuditDrawer />
          <div id="main-content" className="flex-1">
            {children}
          </div>
          <SiteFooter />
        </ThemeProvider>
      </body>
    </html>
  );
}
