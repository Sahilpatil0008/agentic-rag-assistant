import type { TraceStep } from "../types";

const NODE_META: Record<string, { label: string; color: string; icon: string }> = {
  classifier: { label: "Classifier", color: "bg-violet-500", icon: "◈" },
  planner: { label: "Planner", color: "bg-indigo-500", icon: "▤" },
  decomposer: { label: "Decomposer", color: "bg-sky-500", icon: "⑂" },
  router: { label: "Tool Router", color: "bg-cyan-600", icon: "⎔" },
  document_retriever: { label: "Document Search", color: "bg-emerald-500", icon: "📄" },
  web_retriever: { label: "Web Search", color: "bg-amber-500", icon: "🌐" },
  database_retriever: { label: "Database Query", color: "bg-teal-600", icon: "🗄" },
  grader: { label: "Evidence Grader", color: "bg-rose-500", icon: "⚖" },
  rewriter: { label: "Query Rewriter", color: "bg-orange-500", icon: "↻" },
  aggregator: { label: "Aggregator", color: "bg-blue-500", icon: "≡" },
  generator: { label: "Answer Generator", color: "bg-fuchsia-500", icon: "✍" },
  verifier: { label: "Answer Verifier", color: "bg-green-600", icon: "✓" },
  next_task: { label: "Next Task", color: "bg-zinc-500", icon: "→" },
};

export function nodeMeta(node: string) {
  return NODE_META[node] || { label: node, color: "bg-zinc-500", icon: "•" };
}

function statusBadge(step: TraceStep) {
  if (step.status === "error")
    return <span className="text-[10px] font-semibold text-red-600 dark:text-red-400">ERROR</span>;
  if (step.status === "warning")
    return <span className="text-[10px] font-semibold text-amber-600 dark:text-amber-400">WARN</span>;
  if (step.status === "running")
    return <span className="text-[10px] font-semibold text-sky-600 dark:text-sky-400">RUNNING</span>;
  return null;
}

export default function TraceTimeline({ trace }: { trace: TraceStep[] }) {
  if (trace.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-zinc-300 p-6 text-center text-sm text-zinc-500 dark:border-zinc-700">
        The execution trace will appear here as the agent plans, retrieves, grades and verifies.
      </div>
    );
  }
  return (
    <ol className="space-y-2">
      {trace.map((s, i) => {
        const meta = nodeMeta(s.node);
        const isLast = i === trace.length - 1;
        return (
          <li
            key={`${s.step}-${s.node}-${i}`}
            className="animate-step-in relative flex gap-3 rounded-lg border border-zinc-200 bg-white p-3 dark:border-zinc-800 dark:bg-zinc-900"
          >
            <div className="flex flex-col items-center">
              <span
                className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-xs font-bold text-white ${meta.color}`}
              >
                {s.step}
              </span>
              {!isLast && <span className="mt-1 w-px flex-1 bg-zinc-200 dark:bg-zinc-700" />}
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-semibold">{meta.label}</span>
                <span className="text-xs text-zinc-500">{s.action}</span>
                {statusBadge(s)}
                {s.retry_count ? (
                  <span className="rounded-full bg-orange-100 px-2 py-0.5 text-[10px] font-semibold text-orange-700 dark:bg-orange-950 dark:text-orange-300">
                    retry {s.retry_count}
                  </span>
                ) : null}
              </div>
              {s.detail ? (
                <p className="mt-1 truncate text-xs text-zinc-500 dark:text-zinc-400" title={s.detail}>
                  {s.detail}
                </p>
              ) : null}
              <div className="mt-1 flex flex-wrap gap-3 text-[11px] text-zinc-400 dark:text-zinc-500">
                {s.duration_ms !== undefined && <span>{s.duration_ms} ms</span>}
                {s.evidence_count !== undefined && s.evidence_count > 0 && (
                  <span>{s.evidence_count} evidence</span>
                )}
                {typeof s.grade === "number" && (
                  <span
                    className={
                      s.grade >= 0.55
                        ? "text-emerald-600 dark:text-emerald-400"
                        : "text-red-500 dark:text-red-400"
                    }
                  >
                    grade {s.grade.toFixed(2)}
                  </span>
                )}
                {s.timestamp && <span>{s.timestamp}</span>}
              </div>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
