import clsx from "clsx";
import { ChartColumn, Columns2, History, Library, Menu, Moon, Plus, Settings2, Sun, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { Button } from "../components/ui";
import { usePreferences } from "../context/PreferencesContext";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";

const NAV = [
  { to: "/", label: "New research", icon: Plus }, { to: "/history", label: "Research history", icon: History },
  { to: "/knowledge", label: "Knowledge base", icon: Library }, { to: "/compare", label: "Compare", icon: Columns2 },
  { to: "/analytics", label: "Analytics", icon: ChartColumn }, { to: "/settings", label: "Settings", icon: Settings2 },
];

export default function AppLayout() {
  const { dark, toggleTheme, prefs } = usePreferences();
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  const { data: system, error } = useAsync(api.system, [pathname], (s) => !s.models.ready, 5000);
  useEffect(() => { setOpen(false); document.querySelector("main")?.scrollTo(0, 0); }, [pathname]);
  const model = prefs.model ?? system?.models.required[0].name;
  const ready = system?.models.ready;

  return (
    <div className="flex h-dvh overflow-hidden">
      {open && <div className="fixed inset-0 z-20 bg-black/40 lg:hidden" onClick={() => setOpen(false)} />}
      <aside className={clsx("fixed inset-y-0 left-0 z-30 flex w-60 flex-col border-r bg-surface transition-transform lg:static lg:visible lg:translate-x-0", open ? "translate-x-0" : "invisible -translate-x-full")}>
        <div className="flex h-16 items-center justify-between pr-3 pl-5">
          <Link to="/" className="flex items-center gap-2.5 leading-tight font-semibold">
            <img src={`${import.meta.env.BASE_URL}favicon.svg`} alt="" className="size-8" /><span>Agentic RAG<span className="block text-xs font-normal text-muted">Research Assistant</span></span>
          </Link>
          <Button variant="ghost" size="icon" className="lg:hidden" aria-label="Close menu" onClick={() => setOpen(false)}><X size={18} /></Button>
        </div>
        <nav className="flex-1 space-y-0.5 p-3" aria-label="Main">
          {NAV.filter((n) => n.to !== "/compare" || system?.engine !== "fast").map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} end={to === "/"} className={({ isActive }) => clsx("flex h-10 items-center gap-3 rounded-lg px-3 text-sm font-medium transition", isActive ? "bg-accent-soft text-accent" : "text-muted hover:bg-raised hover:text-ink")}>
              <Icon size={17} aria-hidden /> {label}
            </NavLink>
          ))}
        </nav>
        <Link to="/settings" className="m-3 rounded-lg border p-3 text-xs hover:bg-raised">
          <span className="flex items-center gap-2 font-medium"><span className={clsx("size-2 rounded-full", ready ? "bg-good" : "bg-warn")} />{ready ? "Models ready" : error ? "Backend offline" : system ? "Models need setup" : "Checking models"}</span>
          <span className="mt-1 block truncate text-muted">{model ?? "–"}</span>
        </Link>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center justify-between border-b bg-surface px-4 lg:px-8">
          <div className="flex items-center gap-2">
            <Button variant="ghost" size="icon" className="lg:hidden" aria-label="Open menu" onClick={() => setOpen(true)}><Menu size={18} /></Button>
            <span className="text-sm font-medium">{NAV.find((n) => (n.to === "/" ? pathname === "/" : pathname.startsWith(n.to)))?.label ?? "Research"}</span>
          </div>
          <Button variant="ghost" size="icon" aria-label={dark ? "Use light theme" : "Use dark theme"} onClick={toggleTheme}>{dark ? <Sun size={17} /> : <Moon size={17} />}</Button>
        </header>
        <main className="relative flex-1 overflow-y-auto"><div className="mx-auto max-w-7xl px-4 py-6 lg:px-8 lg:py-8"><Outlet /></div></main>
      </div>
    </div>
  );
}
