import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import Answer from "../components/Answer";
import Composer from "../components/Composer";
import { Badge, Card, Notice, PageHeader } from "../components/ui";
import { usePreferences } from "../context/PreferencesContext";
import { useRun } from "../hooks/useRun";
import { api } from "../services/api";
import { STATUS, duration, isActive, number, percent } from "../utils/format";

type State = ReturnType<typeof useRun>;

function Column({ title, note, state }: { title: string; note: string; state: State }) {
  const { run, steps, draft, error } = state;
  const active = isActive(run?.status);
  const current = steps.findLast((s) => s.status === "running");
  return (
    <Card className="flex min-w-0 flex-col">
      <div className="flex items-start justify-between gap-3 border-b px-5 py-4"><div><h2 className="font-semibold">{title}</h2><p className="text-xs text-muted">{note}</p></div>{run && <Badge tone={STATUS[run.status].tone}>{STATUS[run.status].label}</Badge>}</div>
      <div className="flex-1 p-5">
        {error && <Notice tone="warn">{error}</Notice>}
        {run?.error && <Notice>{run.error}</Notice>}
        {run && (active ? (draft ? <Answer text={draft} evidence={[]} onCite={() => {}} streaming /> : <p className="working text-muted">{run.status === "queued" ? "Waiting for its turn" : current?.action ?? "Starting"}</p>) : <Answer text={run.answer} evidence={[]} onCite={() => {}} />)}
      </div>
      {run && !active && <p className="border-t px-5 py-3 text-sm"><Link className="font-medium text-accent hover:underline" to={`/runs/${run.id}`}>See evidence and trace</Link></p>}
    </Card>
  );
}

export default function ComparePage() {
  const { options } = usePreferences();
  const [params, setParams] = useSearchParams();
  const [error, setError] = useState("");
  const [starting, setStarting] = useState(false);
  const agent = useRun(params.get("agent"));
  const baseline = useRun(params.get("baseline"));
  const a = agent.run, b = baseline.run;
  const done = a && b && !isActive(a.status) && !isActive(b.status) && a.usage && b.usage;

  const start = async (question: string) => {
    setError(""); setStarting(true);
    try {
      const first = await api.startRun(question, options);
      const second = await api.startRun(question, options, "baseline");
      setParams({ agent: first.run_id, baseline: second.run_id });
    } catch (e) { setError((e as Error).message); }
    setStarting(false);
  };
  return (
    <>
      <PageHeader title="Compare">Run one question through the agent and through a single-pass RAG baseline that uses the same models and files.</PageHeader>
      <Composer key={a?.id} initial={a?.question} onSubmit={start} busy={starting} button="Compare" placeholder="Ask a question to test both systems" compact />
      {error && <div className="mt-4"><Notice>{error}</Notice></div>}
      {params.get("agent") && (
        <div className="mt-6 grid gap-5 lg:grid-cols-2">
          <Column title="Agentic RAG" note="Plans, routes, grades, retries, verifies" state={agent} />
          <Column title="Single-pass baseline" note="One vector search, one answer" state={baseline} />
        </div>
      )}
      {done && (
        <Card className="mt-5 overflow-x-auto">
          <table className="data-table">
            <thead><tr><th scope="col">Measured on this question</th><th scope="col">Agentic RAG</th><th scope="col">Baseline</th></tr></thead>
            <tbody>
              {([["Time", duration(a.duration_ms), duration(b.duration_ms)], ["Searches", a.tool_calls, b.tool_calls], ["Retries", a.retries, b.retries],
                ["Model calls", a.usage!.llm_calls, b.usage!.llm_calls], ["Tokens", number(a.usage!.input_tokens + a.usage!.output_tokens), number(b.usage!.input_tokens + b.usage!.output_tokens)],
                ["Cost", `$${a.usage!.cost_usd.toFixed(4)}`, `$${b.usage!.cost_usd.toFixed(4)}`],
                ["Evidence cited", a.evidence.filter((e) => e.cited).length, b.evidence.filter((e) => e.cited).length],
                ["Average relevance of evidence", ...[a, b].map((r) => { const used = r.evidence.filter((e) => e.meta.used); return percent(used.length ? used.reduce((s, e) => s + e.retrieval_score, 0) / used.length : null); })],
                ["Claims checked against sources", `${a.verification.claims_supported ?? 0} of ${a.verification.claims_checked ?? 0}`, "Not checked"],
              ] as (string | number)[][]).map((r) => <tr key={r[0]}>{r.map((c, i) => <td key={i}>{c}</td>)}</tr>)}
            </tbody>
          </table>
          <p className="border-t px-4 py-3 text-xs text-muted">Accuracy needs a known correct answer. It is measured on the evaluation set under <Link to="/analytics" className="font-medium text-accent hover:underline">Analytics</Link>.</p>
        </Card>
      )}
    </>
  );
}
