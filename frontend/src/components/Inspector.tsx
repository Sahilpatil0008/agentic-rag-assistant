import { Activity, Coins, ListTree, Timer, Wrench, Repeat } from "lucide-react";
import type { ResearchPlan, RunMetrics, TraceStep } from "../types";

interface Props {
  plan?: ResearchPlan | null;
  trace: TraceStep[];
  metrics?: RunMetrics | null;
  running: boolean;
}

export default function Inspector({ plan, trace, metrics, running }: Props) {
  const toolCalls = trace.filter((t) => t.node.endsWith("_retriever")).length;
  const retries = trace.filter((t) => t.node === "rewriter").length;
  const grades = trace.filter((t) => typeof t.grade === "number");
  const avgGrade =
    grades.length > 0
      ? grades.reduce((a, b) => a + (b.grade as number), 0) / grades.length
      : null;
  // Sub-questions may be plain strings or structured task objects
  // ({ question, source_preference, expected_evidence }) — render both.
  const rawSubs = (plan?.sub_questions as unknown[] | undefined) || [];
  const subs = rawSubs.map((s) =>
    typeof s === "string" ? s : ((s as { question?: string })?.question ?? JSON.stringify(s)),
  );

  return (
    <aside className="flex h-full flex-col gap-4 overflow-y-auto">
      <section className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900">
        <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold">
          <ListTree size={14} className="text-indigo-500" /> Research Plan
        </h3>
        {plan?.rationale ? (
          <p className="mb-2 text-xs text-zinc-500 dark:text-zinc-400">{plan.rationale}</p>
        ) : (
          <p className="text-xs text-zinc-400">
            {running ? "Planning…" : "No plan yet — submit a question."}
          </p>
        )}
        {subs.length > 0 && (
          <ol className="mt-2 space-y-1.5">
            {subs.map((s, i) => (
              <li
                key={i}
                className="flex gap-2 rounded-md bg-zinc-50 px-2 py-1.5 text-xs dark:bg-zinc-800/60"
              >
                <span className="font-bold text-indigo-500">{i + 1}.</span>
                <span className="text-zinc-700 dark:text-zinc-300">{s}</span>
              </li>
            ))}
          </ol>
        )}
        {plan && (
          <div className="mt-3 flex gap-2">
            <span
              className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                plan.is_multi_hop
                  ? "bg-indigo-100 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300"
                  : "bg-zinc-100 text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300"
              }`}
            >
              {plan.is_multi_hop ? "MULTI-HOP" : "SIMPLE"}
            </span>
          </div>
        )}
      </section>

      <section className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900">
        <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold">
          <Activity size={14} className="text-rose-500" /> Execution
        </h3>
        <div className="grid grid-cols-2 gap-2 text-xs">
          <Metric
            icon={<Wrench size={12} />}
            label="Tool calls"
            value={metrics?.tool_calls ?? toolCalls}
          />
          <Metric icon={<Repeat size={12} />} label="Retries" value={metrics?.retries ?? retries} />
          <Metric
            icon={<Timer size={12} />}
            label="Duration"
            value={metrics?.duration_ms != null ? `${metrics.duration_ms} ms` : "—"}
          />
          <Metric
            icon={<Activity size={12} />}
            label="Avg grade"
            value={avgGrade != null ? avgGrade.toFixed(2) : "—"}
          />
        </div>
      </section>

      <section className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900">
        <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold">
          <Coins size={14} className="text-amber-500" /> Usage
        </h3>
        <div className="grid grid-cols-2 gap-2 text-xs">
          <Metric label="Tokens" value={metrics?.tokens ?? 0} />
          <Metric
            label="Est. cost"
            value={`$${(metrics?.cost_usd ?? 0).toFixed(4)}`}
          />
          <Metric label="Steps" value={trace.length} />
          <Metric
            label="Status"
            value={running ? "running" : trace.length ? "done" : "idle"}
          />
        </div>
      </section>
    </aside>
  );
}

function Metric({
  icon,
  label,
  value,
}: {
  icon?: React.ReactNode;
  label: string;
  value: React.ReactNode;
}) {
  return (
    <div className="rounded-md bg-zinc-50 px-2.5 py-2 dark:bg-zinc-800/60">
      <div className="flex items-center gap-1 text-[10px] font-medium uppercase tracking-wide text-zinc-400">
        {icon}
        {label}
      </div>
      <div className="mt-0.5 font-mono text-sm font-semibold">{value}</div>
    </div>
  );
}
