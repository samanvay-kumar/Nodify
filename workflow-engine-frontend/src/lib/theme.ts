// Light, dark or follow the operating system. The choice lives in localStorage; index.html applies it
// before React starts, and this module keeps <html class="dark"> in step afterwards.
import { useEffect, useSyncExternalStore } from "react";

export type ThemePreference = "light" | "dark" | "system";

const STORAGE_KEY = "workflow-engine.theme";
const systemQuery = window.matchMedia("(prefers-color-scheme: dark)");
const listeners = new Set<() => void>();

function readPreference(): ThemePreference {
  const saved = localStorage.getItem(STORAGE_KEY);
  return saved === "light" || saved === "dark" ? saved : "system";
}

function apply(preference: ThemePreference) {
  const dark = preference === "dark" || (preference === "system" && systemQuery.matches);
  document.documentElement.classList.toggle("dark", dark);
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function setThemePreference(preference: ThemePreference) {
  if (preference === "system") localStorage.removeItem(STORAGE_KEY);
  else localStorage.setItem(STORAGE_KEY, preference);
  apply(preference);
  listeners.forEach((listener) => listener());
}

/** The saved preference, plus whether the page is dark right now. */
export function useTheme(): { preference: ThemePreference; dark: boolean } {
  const preference = useSyncExternalStore(subscribe, readPreference);
  const dark = useSyncExternalStore(subscribe, () => document.documentElement.classList.contains("dark"));
  useEffect(() => {
    if (preference !== "system") return;
    const onChange = () => {
      apply("system");
      listeners.forEach((listener) => listener());
    };
    systemQuery.addEventListener("change", onChange);
    return () => systemQuery.removeEventListener("change", onChange);
  }, [preference]);
  return { preference, dark };
}
