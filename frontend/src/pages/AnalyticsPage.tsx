import { useEffect, useState } from "react";
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, PieChart, Pie, Cell, Legend, CartesianGrid } from "recharts";
import { PlayCircle, Loader2 } from "lucide-react";
import { api } from "../services/api";
import type { AnalyticsOverview, Comparison, EvalResult } from "../types";

const COLORS = ["#0ea5e9", "#f59e0b", "#10b981", "#8b5cf6", "#ef4444", "#14b8a6"];

export default function AnalyticsPage() {
  const [overview, setOverview] = useState<AnalyticsOverview | null>(null);
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [evals, setEvals] = useState<EvalResult[]>([]);
  const [running, setRunning] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const load = () => {
    api.analyticsOverview().then(setOverview).catch((e) => setErr(String(e.message || e)));
    api.analyticsComparison().then(setComparison).catch(() => {});
    api.evalResults().then(setEvals).catch(() => {});
  };
  useEffect(load, []);

  const runEval = async () => {
    setRunning(true);
    setMsg("");
    setErr("");
    try {
      const r = await api.evaluate("both");
      setMsg(`Evaluated ${r.evaluated} runs (agentic + baseline).`);
      load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setRunning(false);
    }
  };

  const accuracyData = comparison
    ? ["agentic", "baseline"]
        .filter((k) => comparison[k])
        .map((k) => ({
          name: k === "agentic" ? "Agentic RAG" : "Baseline RAG",
          accuracy: +(comparison[k].accuracy * 100).toFixed(1),
        }))
    : [];
  const latencyData = comparison
    ? ["agentic", "baseline"]
        .filter((k) => comparison[k])
        .map((k) => ({
          name: k === "agentic" ? "Agentic RAG" : "Baseline RAG",
          latency: comparison[k].avg_latency_ms,
        }))
    : [];
  const costData = comparison
    ? ["agentic", "baseline"]
        .filter((k) => comparison[k])
        .map((k) => ({
          name: k === "agentic" ? "Agentic RAG" : "Baseline RAG",
          cost: +comparison[k].avg_cost_usd.toFixed(5),
          tokens: comparison[k].avg_tokens,
        }))
    : [];

  const sourceData = overview
    ? Object.entries(overview.source_distribution).map(([name, value]) => ({ name, value }))
    : [];

  // Retry frequency by category (real stored eval rows)
  const retryData: { name: string; retries: number }[] = [];
  const byCat = new Map<string, number[]>();
  evals
    .filter((e) => e.system === "agentic")
    .forEach((e) => {
      const arr = byCat.get(e.category) || [];
      arr.push(e.retries);
      byCat.set(e.category, arr);
    });
  byCat.forEach((arr, cat) =>
    retryData.push({ name: cat, retries: +(arr.reduce((a, b) => a + b, 0) / arr.length).toFixed(2) }),
  );

  const stats = overview
    ? [
        { label: "Research requests", value: overview.total_requests },
        { label: "Successful", value: overview.successful },
        { label: "Avg latency", value: `${overview.avg_latency_ms} ms` },
        { label: "Avg tool calls", value: overview.avg_tool_calls },
        { label: "Avg retries", value: overview.avg_retries },
        { label: "Total tokens", value: overview.total_tokens.toLocaleString() },
        { label: "Est. spend", value: `$${overview.estimated_cost_usd.toFixed(4)}` },
        {
          label: "Agentic accuracy",
          value: comparison?.agentic ? `${(comparison.agentic.accuracy * 100).toFixed(1)}%` : "—",
        },
      ]
    : [];

  const hasComparison = comparison?.agentic && comparison?.baseline;

  return (
    <div className="mx-auto h-full max-w-6xl space-y-6 overflow-y-auto pr-1">
      <div className="flex items-center justify-between">
        <h2 className="text-base font-semibold">Analytics</h2>
        <button
          onClick={runEval}
          disabled={running}
          className="flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
        >
          {running ? <Loader2 size={14} className="animate-spin" /> : <PlayCircle size={14} />}
          {running ? "Running evaluation…" : "Run evaluation (34 questions)"}
        </button>
      </div>
      {msg && <p className="text-xs text-emerald-600">{msg}</p>}
      {err && <p className="text-xs text-red-500">{err}</p>}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {stats.map((s) => (
          <div
            key={s.label}
            className="rounded-xl border border-zinc-200 bg-white p-3 dark:border-zinc-800 dark:bg-zinc-900"
          >
            <p className="text-[10px] font-semibold uppercase tracking-wide text-zinc-400">
              {s.label}
            </p>
            <p className="mt-1 font-mono text-xl font-bold">{s.value}</p>
          </div>
        ))}
      </div>

      {!hasComparison && (
        <p className="rounded-lg border border-dashed border-zinc-300 p-4 text-center text-xs text-zinc-500 dark:border-zinc-700">
          No comparison data yet — run the evaluation to compare Agentic RAG vs baseline.
        </p>
      )}

      {hasComparison && (
        <div className="grid gap-4 md:grid-cols-3">
          <ChartCard title="Accuracy comparison (%)">
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={accuracyData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#52525b33" />
                <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} domain={[0, 100]} />
                <Tooltip formatter={(v: unknown) => `${v}%`} />
                <Bar dataKey="accuracy" fill="#0ea5e9" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </ChartCard>

          <ChartCard title="Latency comparison (ms)">
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={latencyData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#52525b33" />
                <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Bar dataKey="latency" fill="#f59e0b" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </ChartCard>

          <ChartCard title="Avg cost per question ($)">
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={costData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#52525b33" />
                <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => v.toFixed(4)} />
                <Tooltip formatter={(v: unknown) => `$${v}`} />
                <Bar dataKey="cost" fill="#10b981" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </ChartCard>
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        <ChartCard title="Retrieval source distribution">
          {sourceData.length === 0 ? (
            <p className="p-6 text-center text-xs text-zinc-400">No evidence stored yet.</p>
          ) : (
            <ResponsiveContainer width="100%" height={230}>
              <PieChart>
                <Pie
                  data={sourceData}
                  dataKey="value"
                  nameKey="name"
                  innerRadius={55}
                  outerRadius={85}
                  paddingAngle={3}
                >
                  {sourceData.map((_, i) => (
                    <Cell key={i} fill={COLORS[i % COLORS.length]} />
                  ))}
                </Pie>
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <Tooltip />
              </PieChart>
            </ResponsiveContainer>
          )}
        </ChartCard>

        <ChartCard title="Avg retries per question by category">
          {retryData.length === 0 ? (
            <p className="p-6 text-center text-xs text-zinc-400">Run the evaluation to populate.</p>
          ) : (
            <ResponsiveContainer width="100%" height={230}>
              <BarChart data={retryData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#52525b33" />
                <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} allowDecimals />
                <Tooltip />
                <Bar dataKey="retries" fill="#8b5cf6" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </ChartCard>
      </div>
    </div>
  );
}

function ChartCard({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900">
      <h3 className="mb-3 text-sm font-semibold">{title}</h3>
      {children}
    </div>
  );
}
