import { useEffect, useState } from "react";
import { Server, KeyRound, Shield, Gauge } from "lucide-react";
import { api } from "../services/api";
import type { HealthResponse } from "../types";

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
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    api
      .health()
      .then(setHealth)
      .catch((e) => setErr(String(e.message || e)));
  }, []);

  const Row = ({
    icon,
    label,
    ok,
    okText,
    badText,
  }: {
    icon: React.ReactNode;
    label: string;
    ok: boolean | undefined;
    okText: string;
    badText: string;
  }) => (
    <div className="flex items-center gap-3 border-b border-zinc-100 py-3 last:border-0 dark:border-zinc-800/60">
      <span className="text-zinc-400">{icon}</span>
      <span className="flex-1 text-sm font-medium">{label}</span>
      <span
        className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
          ok
            ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300"
            : "bg-zinc-100 text-zinc-500 dark:bg-zinc-800 dark:text-zinc-400"
        }`}
      >
        {ok ? okText : badText}
      </span>
    </div>
  );

  return (
    <div className="mx-auto max-w-2xl space-y-4">
      {err && <p className="text-xs text-red-500">{err}</p>}

      <div className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900">
        <h3 className="mb-1 flex items-center gap-2 text-sm font-semibold">
          <Server size={14} className="text-sky-500" /> Backend status
        </h3>
        {health ? (
          <>
            <Row
              icon={<KeyRound size={14} />}
              label="OpenAI API"
              ok={health.openai_configured}
              okText={`configured (${health.llm_mode})`}
              badText="not set — extractive mode"
            />
            <Row
              icon={<KeyRound size={14} />}
              label="Tavily Search API"
              ok={health.tavily_configured}
              okText="configured"
              badText="not set — web search disabled"
            />
            <Row
              icon={<Shield size={14} />}
              label="Database"
              ok={health.status === "ok"}
              okText={health.database}
              badText="error"
            />
            <p className="mt-3 rounded-md bg-zinc-50 p-3 text-[11px] leading-relaxed text-zinc-500 dark:bg-zinc-800/50 dark:text-zinc-400">
              Keys are read from backend environment variables (<code>.env</code>) and never
              exposed to the browser. Missing keys surface as explicit configuration errors on
              the relevant tool — never as fake responses.
            </p>
          </>
        ) : (
          <p className="text-sm text-zinc-400">Contacting backend…</p>
        )}
      </div>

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
