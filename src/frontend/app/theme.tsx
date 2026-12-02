"use client";

import { createContext, useContext, useCallback, useEffect, useSyncExternalStore, type ReactNode } from "react";

import { apiUrl } from "./service";

type Theme = "dark" | "light";

interface ThemeContextValue {
  theme: Theme;
  setTheme: (theme: Theme) => void;
}

const storageKey = "amdl_theme";
const changeEvent = "amdl-theme-change";
const defaultTheme = "dark";

function isTheme(value: unknown): value is Theme {
  return value === "dark" || value === "light";
}

function readStoredTheme() {
  const value = localStorage.getItem(storageKey);
  return isTheme(value) ? value : null;
}

function subscribe(listener: () => void) {
  window.addEventListener(changeEvent, listener);
  window.addEventListener("storage", listener);
  return () => {
    window.removeEventListener(changeEvent, listener);
    window.removeEventListener("storage", listener);
  };
}

function applyTheme(theme: Theme) {
  localStorage.setItem(storageKey, theme);
  window.dispatchEvent(new Event(changeEvent));
}

const ThemeContext = createContext<ThemeContextValue>({
  theme: defaultTheme,
  setTheme: () => {},
});

export function useTheme() {
  return useContext(ThemeContext);
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const theme = useSyncExternalStore<Theme>(subscribe, () => readStoredTheme() ?? defaultTheme, () => defaultTheme);

  useEffect(() => {
    if (readStoredTheme()) return;
    const request = new AbortController();
    fetch(apiUrl("/api/settings"), { signal: request.signal })
      .then((response) => response.ok ? response.json() : null)
      .then((settings) => {
        if (!request.signal.aborted && !readStoredTheme() && isTheme(settings?.theme)) {
          applyTheme(settings.theme);
        }
      })
      .catch(() => {});
    return () => request.abort();
  }, []);

  const setTheme = useCallback((value: Theme) => {
    applyTheme(value);
    fetch(apiUrl("/api/settings"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ theme: value }),
    }).catch(() => {});
  }, []);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  return (
    <ThemeContext.Provider value={{ theme, setTheme }}>
      {children}
    </ThemeContext.Provider>
  );
}
