import { useRef, useState } from "react";
import {
  ArrowUp,
  Globe,
  Database,
  FileText,
  Loader2,
  Sparkles,
  RotateCcw,
} from "lucide-react";
import { streamResearch } from "../services/api";
import type {
  Citation,
  ResearchPlan,
  RunMetrics,
  StreamDoneEvent,
  TraceStep,
  Verification,
} from "../types";
import TraceTimeline from "../components/TraceTimeline";
import AnswerPanel from "../components/AnswerPanel";
import Inspector from "../components/Inspector";

const EXAMPLES = [
  "What is Retrieval-Augmented Generation?",
  "How does hybrid retrieval improve RAG and how does agentic RAG extend standard RAG?",
  "Show me product sales records from the sales table",
  "What is the capital of Mars?",
  "What is LangGraph and what new features were added recently?",
];

const SOURCES = [
  { id: "documents", label: "Documents", icon: FileText, color: "text-emerald-500" },
  { id: "web", label: "Web", icon: Globe, color: "text-amber-500" },
  { id: "database", label: "Database", icon: Database, color: "text-teal-500" },
];

export default function ResearchPage() {
  const [question, setQuestion] = useState("");
  const [sources, setSources] = useState<string[]>(["documents", "database"]);
  const [running, setRunning] = useState(false);
  const [trace, setTrace] = useState<TraceStep[]>([]);
  const [answer, setAnswer] = useState("");
  const [status, setStatus] = useState("");
  const [citations, setCitations] = useState<Citation[]>([]);
  const [verification, setVerification] = useState<Verification | null>(null);
  const [plan, setPlan] = useState<ResearchPlan | null>(null);
  const [metrics, setMetrics] = useState<RunMetrics | null>(null);
  const [error, setError] = useState("");
  const traceEndRef = useRef<HTMLDivElement>(null);

  const toggleSource = (id: string) =>
    setSources((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));

  const submit = async (q?: string) => {
    const finalQ = (q ?? question).trim();
    if (!finalQ || running) return;
    if (sources.length === 0) {
      setError("Select at least one source.");
      return;
    }
    setQuestion(finalQ);
    setRunning(true);
    setError("");
    setTrace([]);
    setAnswer("");
    setStatus("");
    setCitations([]);
    setVerification(null);
    setPlan(null);
    setMetrics(null);

    await streamResearch(
      { question: finalQ, sources },
      {
        onStep: (step) => setTrace((t) => [...t, step]),
        onDone: (ev: StreamDoneEvent) => {
          setAnswer(ev.answer);
          setStatus(ev.status);
          setMetrics(ev.metrics);
          setPlan(ev.plan || null);
          if (ev.evidence) setCitations(ev.evidence);
          if (ev.verification) setVerification(ev.verification as Verification);
          setRunning(false);
        },
        onError: (msg) => {
          setError(msg);
          setRunning(false);
        },
      },
    );
    setTimeout(() => traceEndRef.current?.scrollIntoView({ behavior: "smooth" }), 100);
  };

  const lastStep = trace[trace.length - 1];
  const liveAction = running && lastStep ? lastStep.action : null;

  return (
    <div className="grid h-full grid-cols-1 gap-4 xl:grid-cols-[1fr_300px]">
      <div className="flex h-full min-w-0 flex-col gap-4 overflow-y-auto pr-1">
        {/* Question input */}
        <div className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900">
          <div className="flex gap-2">
            <textarea
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) submit();
              }}
              rows={2}
              placeholder="Ask a research question… (Ctrl+Enter to run)"
              className="flex-1 resize-none rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-2.5 text-sm outline-none ring-0 placeholder:text-zinc-400 focus:border-sky-400 dark:border-zinc-700 dark:bg-zinc-950 dark:focus:border-sky-600"
            />
            <button
              onClick={() => submit()}
              disabled={running}
              className="flex h-full items-center gap-1.5 self-stretch rounded-lg bg-sky-600 px-4 text-sm font-semibold text-white transition hover:bg-sky-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {running ? <Loader2 size={16} className="animate-spin" /> : <ArrowUp size={16} />}
              {running ? "Researching" : "Research"}
            </button>
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-2">
            <span className="text-[11px] font-semibold uppercase tracking-wide text-zinc-400">
              Sources
            </span>
            {SOURCES.map((s) => {
              const active = sources.includes(s.id);
              return (
                <button
                  key={s.id}
                  onClick={() => toggleSource(s.id)}
                  className={`flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition ${
                    active
                      ? "border-sky-400 bg-sky-50 text-sky-700 dark:border-sky-600 dark:bg-sky-950 dark:text-sky-300"
                      : "border-zinc-200 text-zinc-400 hover:border-zinc-300 dark:border-zinc-700"
                  }`}
                >
                  <s.icon size={12} className={active ? s.color : ""} />
                  {s.label}
                </button>
              );
            })}
          </div>

          {!answer && !running && trace.length === 0 && (
            <div className="mt-3 flex flex-wrap gap-2">
              {EXAMPLES.map((ex) => (
                <button
                  key={ex}
                  onClick={() => submit(ex)}
                  className="flex items-center gap-1 rounded-md border border-zinc-200 bg-zinc-50 px-2.5 py-1.5 text-left text-xs text-zinc-600 transition hover:border-sky-300 hover:text-sky-700 dark:border-zinc-700 dark:bg-zinc-800/50 dark:text-zinc-300"
                >
                  <Sparkles size={11} className="shrink-0 text-amber-400" />
                  {ex}
                </button>
              ))}
            </div>
          )}

          {error && (
            <p className="mt-3 rounded-md bg-red-50 px-3 py-2 text-xs text-red-600 dark:bg-red-950 dark:text-red-300">
              {error}
            </p>
          )}
        </div>

        {/* Live activity */}
        {running && (
          <div className="flex items-center gap-2 rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-xs text-sky-700 dark:border-sky-900 dark:bg-sky-950 dark:text-sky-300">
            <Loader2 size={13} className="animate-spin" />
            <span className="pulse-dot">●</span>
            Agent active: {liveAction || "starting…"}
          </div>
        )}

        {/* Trace */}
        {trace.length > 0 && (
          <section>
            <h2 className="mb-2 flex items-center gap-2 text-sm font-semibold">
              Research Trace
              <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-[10px] font-bold text-zinc-500 dark:bg-zinc-800">
                {trace.length} steps
              </span>
            </h2>
            <TraceTimeline trace={trace} />
            <div ref={traceEndRef} />
          </section>
        )}

        {/* Answer */}
        {(answer || running) && (
          <AnswerPanel
            answer={answer}
            status={status}
            citations={citations}
            verification={verification}
            question={question}
            trace={trace}
            metrics={metrics}
          />
        )}
      </div>

      {/* Right inspector */}
      <div className="hidden h-full xl:block">
        <Inspector plan={plan} trace={trace} metrics={metrics} running={running} />
      </div>
    </div>
  );
}
