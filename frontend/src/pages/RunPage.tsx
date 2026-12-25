import { Check, Copy, Download, RotateCcw, ShieldAlert, ShieldCheck, Square } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import Answer from "../components/Answer";
import Composer from "../components/Composer";
import EvidenceList from "../components/EvidenceList";
import ResearchPlan from "../components/ResearchPlan";
import Trace from "../components/Trace";
import { Badge, Button, Card, Notice } from "../components/ui";
import { usePreferences } from "../context/PreferencesContext";
import { useRun } from "../hooks/useRun";
import { api } from "../services/api";
import { download } from "../services/transport";
import type { RunDetail } from "../types";
import { STATUS, duration, isActive, number, percent } from "../utils/format";

function Elapsed({ since }: { since: string }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const id = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(id); }, []);
  return <>{duration(Math.max(0, Math.floor((now - new Date(since).getTime()) / 1000) * 1000))}</>;
}

function Verification({ run }: { run: RunDetail }) {
  const v = run.verification;
  if (!v.claims_checked) return null;
  const clean = v.claims_supported === v.claims_checked && !v.contradiction;
  const Icon = clean ? ShieldCheck : ShieldAlert;
  return (
    <div className="mt-6 border-t pt-4 text-sm">
      <p className="flex items-center gap-2 font-medium">
        <Icon size={17} className={clean ? "text-good" : "text-warn"} aria-hidden />
        {v.claims_supported} of {v.claims_checked} claims match their cited source
      </p>
      {v.contradiction && <p className="mt-2 text-warn">Sources disagree: {v.contradiction}</p>}
      {!!v.removed?.length && (
        <details className="mt-2 text-muted">
          <summary>Removed during verification ({v.removed.length})</summary>
          <ul className="mt-2 list-disc space-y-1 pl-5">{v.removed.map((r, i) => <li key={i}>{r.text} <span className="text-warn">({r.reason})</span></li>)}</ul>
        </details>
      )}
    </div>
  );
}

function Usage({ run, steps }: { run: RunDetail; steps: number }) {
  const rows: [string, string][] = [
    ["Model", run.model], ["Model calls", run.usage ? number(run.usage.llm_calls) : "–"],
    ...(run.usage?.input_tokens ? [["Tokens", `${number(run.usage.input_tokens)} in, ${number(run.usage.output_tokens)} out`] as [string, string]] : []),
    ["Cost", run.usage ? (run.usage.cost_usd ? `$${run.usage.cost_usd.toFixed(4)}` : "$0 (local)") : "–"],
    ["Searches", number(run.tool_calls)], ["Retries", number(run.retries)], ["Steps", number(steps)],
    ["Questions answered", run.verification.sub_questions ? `${run.verification.sub_questions_answered} of ${run.verification.sub_questions}` : "–"],
  ];
  return <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-sm">{rows.map(([k, v]) => <div key={k} className="contents"><dt className="text-muted">{k}</dt><dd className="text-right wrap-anywhere tabular-nums">{v}</dd></div>)}</dl>;
}

export default function RunPage() {
  const { id = null } = useParams();
  const { run, steps, draft, error, reload } = useRun(id);
  const { options } = usePreferences();
  const navigate = useNavigate();
  const [copied, setCopied] = useState(false);
  const [problem, setProblem] = useState("");
  const [focus, setFocus] = useState({ n: 0, key: 0 });
  const cite = useCallback((n: number) => setFocus((f) => ({ n, key: f.key + 1 })), []);
  useEffect(() => { setFocus({ n: 0, key: 0 }); setProblem(""); }, [id]);

  const act = async (work: () => Promise<unknown>) => { setProblem(""); try { await work(); } catch (e) { setProblem((e as Error).message); } };
  if (!run) return error ? <Notice action={<Link to="/history" className="font-semibold underline">Research history</Link>}>{error}</Notice> : <p className="text-sm text-muted">Loading research</p>;

  const active = isActive(run.status);
  const current = steps.findLast((s) => s.status === "running");
  const graded = run.tasks.filter((t) => t.grade.evidence_score != null);
  const text = active ? draft : run.answer;

  return (
    <div className="grid items-start gap-8 xl:grid-cols-[minmax(0,1fr)_21rem]">
      <div className="min-w-0 space-y-7">
        <header>
          {run.session_runs.length > 1 && (
            <nav aria-label="Questions in this session" className="mb-3 flex flex-wrap gap-x-4 gap-y-1 text-sm">
              {run.session_runs.map((s, i) => s.id === run.id ? <span key={s.id} className="font-medium">Question {i + 1}</span> : <Link key={s.id} to={`/runs/${s.id}`} title={s.question} className="text-muted hover:text-accent">Question {i + 1}</Link>)}
            </nav>
          )}
          <h1 className="font-serif text-3xl leading-tight font-semibold tracking-tight text-balance wrap-anywhere">{run.question}</h1>
          <div className="mt-3 flex flex-wrap items-center gap-3 text-sm text-muted">
            <Badge tone={STATUS[run.status].tone}>{STATUS[run.status].label}</Badge>
            <span className="tabular-nums">{active ? <Elapsed since={run.created_at} /> : duration(run.duration_ms)}</span>
            {graded.length > 0 && <span>Average evidence grade {percent(graded.reduce((a, t) => a + t.grade.evidence_score!, 0) / graded.length)}</span>}
            {run.system === "baseline" && <span>Single-pass baseline</span>}
            <span className="flex gap-1 sm:ml-auto">
              {active && <Button size="sm" variant="danger" onClick={() => act(() => api.cancelRun(run.id))}><Square size={13} aria-hidden /> Stop</Button>}
              {!active && run.answer && (
                <>
                  <Button size="sm" variant="ghost" onClick={() => act(async () => { await navigator.clipboard.writeText(run.answer); setCopied(true); setTimeout(() => setCopied(false), 1500); })}>{copied ? <Check size={14} aria-hidden /> : <Copy size={14} aria-hidden />} {copied ? "Copied" : "Copy answer"}</Button>
                  <Button size="sm" variant="ghost" onClick={() => act(() => download(`/api/research/${run.id}/export`, `research-${run.id.slice(0, 8)}.md`))}><Download size={14} aria-hidden /> Export report</Button>
                </>
              )}
            </span>
          </div>
        </header>

        {(error || problem) && <Notice tone={problem ? "bad" : "warn"}>{problem || error}</Notice>}
        {["failed", "interrupted", "cancelled"].includes(run.status) && (
          <Notice tone={run.status === "failed" ? "bad" : "warn"} action={<Button size="sm" onClick={() => act(async () => { await api.resumeRun(run.id); reload(); })}><RotateCcw size={14} aria-hidden /> Resume</Button>}>
            {run.error || "This run did not finish."} Resuming continues from the last completed step.
          </Notice>
        )}

        {(text || active) && (
          <Card className="p-5 sm:p-7" aria-live="polite">
            {text ? <Answer text={text} evidence={run.evidence} onCite={cite} streaming={active} />
              : <p className="working text-muted">{run.status === "queued" ? "Waiting for another run to finish" : current?.action ?? "Starting"}</p>}
            {active && text && current?.node === "verifier" && <p className="working mt-4 border-t pt-4 text-sm text-muted">Checking each claim against its source</p>}
            {!active && <Verification run={run} />}
          </Card>
        )}
        <ResearchPlan run={run} steps={steps} />
        {!active && <EvidenceList evidence={run.evidence} focus={focus} />}
        {!active && run.answer && run.system === "agentic" && (
          <Composer key={run.id} compact placeholder="Ask a follow-up" button="Ask" onSubmit={(q) => act(async () => navigate(`/runs/${(await api.startRun(q, options, "agentic", run.session_id)).run_id}`))} />
        )}
      </div>

      <aside className="space-y-6 xl:sticky xl:top-0" aria-label="Execution details">
        {!active && run.usage && <Card className="p-5"><h2 className="mb-3 text-sm font-semibold">Run details</h2><Usage run={run} steps={steps.length} /></Card>}
        <Card className="p-5 xl:max-h-[calc(100dvh-8rem)] xl:overflow-y-auto"><h2 className="mb-4 text-sm font-semibold">Execution trace</h2><Trace steps={steps} /></Card>
      </aside>
    </div>
  );
}
