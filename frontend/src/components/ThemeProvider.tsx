"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";

export type ThemeMode = "dark" | "light";

interface ThemeContextValue {
  theme: ThemeMode;
  toggleTheme: () => void;
  setTheme: (next: ThemeMode) => void;
}

const ThemeContext = createContext<ThemeContextValue>({
  theme: "dark",
  toggleTheme: () => {},
  setTheme: () => {},
});

export function useTheme() {
  return useContext(ThemeContext);
}

/**
 * Synchronized theme provider.
 *
 * The inline script in `layout.tsx` sets `data-theme` on <html> before first
 * paint, so there is no flash. On toggle we flip the attribute synchronously
 * while transitions/animations are frozen for a single frame, then release —
 * every node switches in the same paint with no veil, blur or input lock.
 */
export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const [theme, setThemeState] = useState<ThemeMode>("dark");
  const frameRef = useRef<number | null>(null);

  useEffect(() => {
    const current: ThemeMode =
      document.documentElement.dataset.theme === "light" ? "light" : "dark";
    const initRaf = window.requestAnimationFrame(() => setThemeState(current));
    return () => {
      window.cancelAnimationFrame(initRaf);
      if (frameRef.current !== null) {
        window.cancelAnimationFrame(frameRef.current);
      }
      document.documentElement.classList.remove("theme-freezing");
    };
  }, []);

  const applyTheme = useCallback((next: ThemeMode) => {
    const root = document.documentElement;
    if (root.dataset.theme === next) {
      setThemeState(next);
      return;
    }

    root.classList.add("theme-freezing");
    root.dataset.theme = next;
    root.style.colorScheme = next;
    setThemeState(next);
    try {
      window.localStorage.setItem("pitchatlas-theme", next);
    } catch {
      // storage may be unavailable (private mode); theme still applies for the session
    }
    window.dispatchEvent(new CustomEvent("pitchatlas-theme-change", { detail: next }));

    // Force a synchronous style flush, then unfreeze on the next frame.
    void root.offsetHeight;
    if (frameRef.current !== null) {
      window.cancelAnimationFrame(frameRef.current);
    }
    frameRef.current = window.requestAnimationFrame(() => {
      root.classList.remove("theme-freezing");
      frameRef.current = null;
    });
  }, []);

  const toggleTheme = useCallback(() => {
    const current: ThemeMode =
      document.documentElement.dataset.theme === "light" ? "light" : "dark";
    applyTheme(current === "dark" ? "light" : "dark");
  }, [applyTheme]);

  return (
    <ThemeContext.Provider
      value={{
        theme,
        toggleTheme,
        setTheme: applyTheme,
      }}
    >
      {children}
    </ThemeContext.Provider>
  );
}

export function ThemeToggle() {
  const { theme, toggleTheme } = useTheme();
  const isDark = theme === "dark";

  return (
    <button
      type="button"
      onClick={toggleTheme}
      aria-label={`Switch to ${isDark ? "light" : "dark"} mode`}
      title={isDark ? "Switch to light mode" : "Switch to dark mode"}
      className="inline-flex h-8 items-center gap-1.5 rounded-full border border-border-strong bg-elevated px-2.5 text-[11px] font-semibold text-text-secondary transition-colors hover:border-accent-emerald hover:text-text-primary"
    >
      <span
        aria-hidden="true"
        className="flex h-4 w-4 items-center justify-center rounded-full bg-accent-emerald-soft text-accent-emerald"
      >
        {isDark ? (
          <svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor">
            <path d="M21 12.79A9 9 0 1 1 11.21 3a7 7 0 0 0 9.79 9.79z" />
          </svg>
        ) : (
          <svg
            width="11"
            height="11"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.3"
          >
            <circle cx="12" cy="12" r="4.5" />
            <path d="M12 2v2.5M12 19.5V22M4.93 4.93l1.77 1.77M17.3 17.3l1.77 1.77M2 12h2.5M19.5 12H22M4.93 19.07l1.77-1.77M17.3 6.7l1.77-1.77" />
          </svg>
        )}
      </span>
      <span className="hidden sm:inline">{isDark ? "Dark" : "Light"}</span>
    </button>
  );
}
