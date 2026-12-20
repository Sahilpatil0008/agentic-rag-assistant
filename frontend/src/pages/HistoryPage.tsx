import { useEffect, useState } from "react";
import { RotateCcw, Search, ChevronRight } from "lucide-react";
import { api } from "../services/api";
import type { RunDetail, RunListItem } from "../types";
import TraceTimeline from "../components/TraceTimeline";
import AnswerPanel from "../components/AnswerPanel";

export default function HistoryPage() {
  const [runs, setRuns] = useState<RunListItem[]>([]);
  const [selected, setSelected] = useState<RunDetail | null>(null);
  const [q, setQ] = useState("");
  const [err, setErr] = useState("");

  const load = () => {
    api
      .listRuns()
      .then(setRuns)
      .catch((e) => setErr(String(e.message || e)));
  };
  useEffect(load, []);

  const open = (id: string) => {
    api
      .getRun(id)
      .then(setSelected)
      .catch((e) => setErr(String(e.message || e)));
  };

  const filtered = runs.filter((r) => r.question.toLowerCase().includes(q.toLowerCase()));

  return (
    <div className="grid h-full grid-cols-1 gap-4 lg:grid-cols-[340px_1fr]">
      <div className="flex h-full flex-col overflow-hidden rounded-xl border border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900">
        <div className="border-b border-zinc-200 p-3 dark:border-zinc-800">
          <div className="flex items-center gap-2 rounded-md bg-zinc-100 px-2.5 py-1.5 dark:bg-zinc-800">
            <Search size={13} className="text-zinc-400" />
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Filter research history…"
              className="w-full bg-transparent text-xs outline-none placeholder:text-zinc-400"
            />
          </div>
        </div>
        <div className="flex-1 overflow-y-auto">
          {filtered.length === 0 && (
            <p className="p-4 text-xs text-zinc-400">No research runs yet.</p>
          )}
          {filtered.map((r) => (
            <button
              key={r.run_id}
              onClick={() => open(r.run_id)}
              className={`flex w-full items-start gap-2 border-b border-zinc-100 px-3 py-3 text-left transition hover:bg-zinc-50 dark:border-zinc-800/60 dark:hover:bg-zinc-800/40 ${
                selected?.run_id === r.run_id ? "bg-sky-50 dark:bg-sky-950/40" : ""
              }`}
            >
              <div className="min-w-0 flex-1">
                <p className="truncate text-xs font-medium">{r.question}</p>
                <p className="mt-1 text-[10px] text-zinc-400">
                  {new Date(r.created_at).toLocaleString()} · {r.duration_ms} ms ·{" "}
                  {r.tokens} tok · ${r.cost_usd.toFixed(4)}
                </p>
              </div>
              <span
                className={`mt-0.5 rounded px-1.5 py-0.5 text-[9px] font-bold ${
                  r.status === "completed"
                    ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300"
                    : "bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300"
                }`}
              >
                {r.status.toUpperCase()}
              </span>
              <ChevronRight size={13} className="mt-1 shrink-0 text-zinc-300" />
            </button>
          ))}
        </div>
      </div>

      <div className="h-full overflow-y-auto pr-1">
        {err && <p className="mb-3 text-xs text-red-500">{err}</p>}
        {!selected && (
          <div className="flex h-full items-center justify-center rounded-xl border border-dashed border-zinc-300 text-sm text-zinc-400 dark:border-zinc-700">
            Select a run to inspect its trace and answer
          </div>
        )}
        {selected && (
          <div className="space-y-4">
            <div className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900">
              <div className="mb-2 flex items-center justify-between">
                <h3 className="text-sm font-semibold">Question</h3>
                <button
                  onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })}
                  className="flex items-center gap-1 text-xs text-zinc-400 hover:text-zinc-600"
                >
                  <RotateCcw size={11} /> top
                </button>
              </div>
              <p className="text-sm text-zinc-700 dark:text-zinc-300">{selected.question}</p>
              <div className="mt-2 flex gap-4 text-[11px] text-zinc-400">
                <span>{selected.trace.length} trace steps</span>
                <span>{selected.metrics.tokens} tokens</span>
                <span>{selected.metrics.tool_calls} tool calls</span>
                <span>{selected.metrics.retries} retries</span>
              </div>
            </div>
            <AnswerPanel
              answer={selected.answer}
              status={selected.status}
              citations={selected.evidence || []}
              question={selected.question}
              trace={selected.trace}
              metrics={selected.metrics}
            />
            <section>
              <h3 className="mb-2 text-sm font-semibold">Execution Trace</h3>
              <TraceTimeline trace={selected.trace} />
            </section>
          </div>
        )}
      </div>
    </div>
  );
}
