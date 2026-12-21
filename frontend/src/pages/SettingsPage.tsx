import { Gauge } from "lucide-react";

const LIMITS = [
  ["Max sub-questions", "5 per research request"],
  ["Retries per sub-question", "2 (configurable)"],
  ["Retrieval operations", "15 max (hard stop)"],
  ["LLM calls", "20 max (configurable)"],
  ["Cost budget", "$1.00 per run (configurable)"],
  ["Request timeout", "180 seconds"],
  ["Max document size", "20 MB"],
  ["Chunk size / overlap", "1000 / 200 tokens"],
];

export default function SettingsPage() {
  return (
    <div className="mx-auto h-full max-w-2xl space-y-4 overflow-y-auto pr-1">
      <div className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900">
        <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold">
          <Gauge size={14} className="text-amber-500" /> Execution limits
        </h3>
        <ul className="divide-y divide-zinc-100 dark:divide-zinc-800/60">
          {LIMITS.map(([k, v]) => (
            <li key={k} className="flex items-center justify-between py-2 text-xs">
              <span className="text-zinc-500 dark:text-zinc-400">{k}</span>
              <span className="font-mono font-medium">{v}</span>
            </li>
          ))}
        </ul>
        <p className="mt-3 text-[11px] text-zinc-400">
          When a budget is reached the workflow stops further research and answers from
          sufficiently supported evidence — it never silently exceeds limits.
        </p>
      </div>
    </div>
  );
}
