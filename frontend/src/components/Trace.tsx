import clsx from "clsx";
import type { TraceStep } from "../types";
import { duration, percent } from "../utils/format";

const AGENT: Record<string, string> = {
  classifier: "Question classifier", planner: "Research planner", decomposer: "Query decomposer", router: "Tool router",
  document_retriever: "Document search", web_retriever: "Web search", database_retriever: "Database query",
  grader: "Evidence grader", rewriter: "Query rewriter", aggregator: "Evidence aggregator", generator: "Answer writer",
  verifier: "Answer verifier", budget: "Budget control",
};

/** The execution trace. Every entry is a step the backend actually ran. */
export default function Trace({ steps }: { steps: TraceStep[] }) {
  if (!steps.length) return <p className="px-1 text-sm text-muted">Steps appear here as they run.</p>;
  return (
    <ol className="relative">
      <span className="absolute top-3 bottom-3 left-[5px] w-px bg-line-strong" aria-hidden />
      {steps.map((s) => (
        <li key={s.step} className="relative pb-4 pl-6 last:pb-0">
          <span aria-label={s.status} className={clsx("absolute top-[5px] left-0 size-[11px] rounded-full border-2 border-surface ring-1",
            s.status === "running" ? "working bg-accent ring-accent" : s.status === "success" ? "bg-good ring-good" : s.status === "warning" ? "bg-warn ring-warn" : "bg-bad ring-bad")} />
          <div className="flex items-baseline justify-between gap-3">
            <p className="text-sm font-medium">{s.action}</p>
            <span className="shrink-0 text-xs text-muted tabular-nums">{s.status === "running" ? "running" : duration(s.duration_ms)}</span>
          </div>
          <p className="text-xs text-muted">
            {s.step}. {AGENT[s.node] ?? s.node}
            {s.task !== null && `, question ${s.task + 1}`}
            {s.grade !== null && `, grade ${percent(s.grade)}`}
            {s.retry_count > 0 && `, retry ${s.retry_count}`}
          </p>
          {s.query && ["document_retriever", "web_retriever", "database_retriever"].includes(s.node) && <p className="mt-1 text-xs wrap-anywhere">Searched for: {s.query}</p>}
          {s.detail && <p className={clsx("mt-1 text-xs leading-relaxed wrap-anywhere", s.detail.startsWith("SELECT") || s.detail.startsWith("WITH") ? "font-mono" : "text-muted")}>{s.detail}</p>}
        </li>
      ))}
    </ol>
  );
}
