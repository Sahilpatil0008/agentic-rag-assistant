import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import type { Limits, ResearchOptions, Source } from "../types";

export interface Preferences {
  sources: Source[];
  model: string | null;
  limits: Partial<Limits>;
  documentIds: string[] | null;
  datasets: string[] | null;
}
const DEFAULTS: Preferences = { sources: ["documents", "database"], model: null, limits: {}, documentIds: null, datasets: null };

function load(): Preferences {
  try {
    return { ...DEFAULTS, ...JSON.parse(localStorage.getItem("preferences") ?? "{}") };
  } catch {
    return DEFAULTS;
  }
}

const Context = createContext<{
  prefs: Preferences; update: (p: Partial<Preferences>) => void; options: ResearchOptions; dark: boolean; toggleTheme: () => void;
} | null>(null);

/** Theme and research settings, kept in this browser. */
export function PreferencesProvider({ children }: { children: ReactNode }) {
  const [prefs, setPrefs] = useState(load);
  const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"));
  useEffect(() => localStorage.setItem("preferences", JSON.stringify(prefs)), [prefs]);
  useEffect(() => { document.documentElement.classList.toggle("dark", dark); }, [dark]);

  const value = useMemo(() => ({
    prefs, dark,
    update: (p: Partial<Preferences>) => setPrefs((old) => ({ ...old, ...p })),
    toggleTheme: () => setDark((d) => { localStorage.setItem("theme", d ? "light" : "dark"); return !d; }),
    options: { sources: prefs.sources, model: prefs.model, limits: prefs.limits, document_ids: prefs.documentIds, datasets: prefs.datasets },
  }), [prefs, dark]);
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function usePreferences() {
  const value = useContext(Context);
  if (!value) throw new Error("usePreferences needs PreferencesProvider");
  return value;
}
