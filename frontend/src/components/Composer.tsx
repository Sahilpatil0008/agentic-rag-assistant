import clsx from "clsx";
import { ArrowUp, Database, FileText, Globe } from "lucide-react";
import { useState, type FormEvent } from "react";
import { usePreferences } from "../context/PreferencesContext";
import type { Source } from "../types";
import { Button } from "./ui";

const SOURCES: { id: Source; label: string; icon: typeof Globe; hint: string }[] = [
  { id: "documents", label: "Documents", icon: FileText, hint: "Search the text of your files" },
  { id: "database", label: "Database", icon: Database, hint: "Run read-only SQL on tables found in your files" },
  { id: "web", label: "Web", icon: Globe, hint: "Sends search queries to search services such as DuckDuckGo, Google News, Bing and Wikipedia. Everything else stays on this machine." },
];

export default function Composer({ onSubmit, busy, placeholder, compact, initial = "", button = "Research", showSources = true }: {
  onSubmit: (question: string) => void; busy?: boolean; placeholder: string; compact?: boolean; initial?: string; button?: string; showSources?: boolean;
}) {
  const { prefs, update } = usePreferences();
  const [text, setText] = useState(initial);
  const ready = text.trim().length > 2 && !busy && prefs.sources.length > 0;
  const submit = (e?: FormEvent) => { e?.preventDefault(); if (ready) onSubmit(text.trim()); };
  const toggle = (id: Source) => update({ sources: prefs.sources.includes(id) ? prefs.sources.filter((s) => s !== id) : [...prefs.sources, id] });

  return (
    <form onSubmit={submit} className="rounded-xl border border-line-strong bg-surface transition focus-within:border-accent">
      <label className="sr-only" htmlFor="question">Research question</label>
      <textarea id="question" value={text} onChange={(e) => setText(e.target.value)} rows={compact ? 1 : 3} maxLength={2000} placeholder={placeholder}
        onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) submit(e); }}
        className={clsx("block w-full resize-none bg-transparent px-4 pt-3.5 outline-none placeholder:text-muted", compact ? "text-[0.9375rem]" : "text-lg")} />
      <div className="flex flex-wrap items-center justify-between gap-3 px-3 pt-1 pb-3">
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Sources">
          {showSources && SOURCES.map(({ id, label, icon: Icon, hint }) => {
            const on = prefs.sources.includes(id);
            return (
              <button key={id} type="button" aria-pressed={on} title={hint} onClick={() => toggle(id)}
                className={clsx("flex h-8 items-center gap-1.5 rounded-lg border px-2.5 text-[0.8125rem] font-medium transition",
                  on ? "border-accent bg-accent-soft text-accent" : "border-line text-muted hover:border-line-strong")}>
                <Icon size={14} aria-hidden /> {label}
              </button>
            );
          })}
        </div>
        <Button type="submit" variant="primary" size="sm" disabled={!ready}><ArrowUp size={15} aria-hidden /> {busy ? "Starting" : button}</Button>
      </div>
      {showSources && prefs.sources.length === 0 && <p className="px-4 pb-3 text-sm text-warn">Turn on at least one source.</p>}
    </form>
  );
}
