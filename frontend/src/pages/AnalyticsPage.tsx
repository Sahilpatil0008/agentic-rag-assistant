import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Badge, Button, Card, Empty, Notice, PageHeader } from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import { embedded } from "../services/transport";
import type { SystemScore } from "../types";
import { SOURCE_COLOR, SOURCE_LABEL, duration, number, percent, plural, when } from "../utils/format";

const AGENT = "var(--c1)", BASE = "var(--c2)";
const axis = { stroke: "var(--line-strong)", tick: { fill: "var(--muted)", fontSize: 12 }, tickLine: false } as const;
const CATEGORY: Record<string, string> = { simple: "Simple", "multi-hop": "Multi-hop", "cross-source": "Cross-source", database: "Database", insufficient: "Unanswerable" };

const inTime = (s: number) => duration(s * 1000);

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return <div className="bg-surface p-4"><p className="text-xs text-muted">{label}</p><p className="mt-1 text-2xl font-semibold tracking-tight">{value}</p>{note && <p className="text-xs text-muted">{note}</p>}</div>;
}

type Row = Record<string, string | number | null>;
function Chart({ title, note, rows, series, format, axisFormat = format, height = 240, colorBy }: {
  title: string; note?: string; rows: Row[]; series: { key: string; name: string; color: string }[]; format: (n: number) => string; axisFormat?: (n: number) => string; height?: number; colorBy?: (row: Row) => string;
}) {
  return (
    <Card className="min-w-0 p-5">
      <h3 className="text-sm font-semibold">{title}</h3>
      {note && <p className="text-xs text-muted">{note}</p>}
      <div className="mt-4" style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={colorBy ? rows.map((r) => ({ ...r, fill: colorBy(r) })) : rows} margin={{ top: 4, right: 4, left: 0, bottom: 0 }} barGap={2} barCategoryGap="28%">
            <CartesianGrid vertical={false} stroke="var(--line)" />
            <XAxis dataKey="name" {...axis} interval={rows.length > 8 ? "preserveStartEnd" : 0} />
            <YAxis {...axis} axisLine={false} width={56} tickFormatter={axisFormat} allowDecimals={false} />
            <Tooltip cursor={{ fill: "var(--raised)" }} formatter={(v) => format(Number(v))}
              contentStyle={{ background: "var(--surface)", border: "1px solid var(--line-strong)", borderRadius: 8, color: "var(--ink)", fontSize: 13 }} itemStyle={{ color: "var(--ink)" }} />
            {series.length > 1 && <Legend iconType="circle" iconSize={8} formatter={(v) => <span style={{ color: "var(--ink)", fontSize: 13 }}>{v}</span>} />}
            {series.map((s) => <Bar key={s.key} dataKey={s.key} name={s.name} fill={s.color} maxBarSize={32} radius={[4, 4, 0, 0]} isAnimationActive={false} />)}
          </BarChart>
        </ResponsiveContainer>
      </div>
    </Card>
  );
}

function Scores({ agentic, baseline }: { agentic?: SystemScore; baseline?: SystemScore }) {
  const rows: [string, string, (s: SystemScore) => string][] = [
    ["Answer accuracy", "Share of required facts stated, or a correct refusal", (s) => percent(s.accuracy)],
    ["Fully correct answers", "Every required fact present", (s) => `${s.fully_correct} of ${s.n}`],
    ["Multi-hop accuracy", "", (s) => percent(s.multi_hop_accuracy)],
    ["Citation precision", "Cited evidence that comes from a source holding the answer", (s) => percent(s.citation_precision)],
    ["Citation coverage", "Claims that carry a valid citation", (s) => percent(s.citation_coverage)],
    ["Retrieval relevance", "Needed sources that reached the answer writer", (s) => percent(s.retrieval_relevance)],
    ["Average steps", "", (s) => s.steps.toFixed(1)], ["Average searches", "", (s) => s.tool_calls.toFixed(1)], ["Average retries", "", (s) => s.retries.toFixed(2)],
    ["Average time", "", (s) => duration(s.latency_ms)], ["Average tokens", "", (s) => number(Math.round(s.tokens))], ["Average cost", "", (s) => `$${s.cost_usd.toFixed(4)}`],
  ];
  return (
    <Card className="overflow-x-auto">
      <table className="data-table">
        <thead><tr><th scope="col">Metric</th><th scope="col">Agentic RAG</th><th scope="col">Baseline</th></tr></thead>
        <tbody>{rows.map(([label, help, get]) => <tr key={label}><td>{label}{help && <span className="block text-xs text-muted">{help}</span>}</td><td className="font-semibold">{agentic ? get(agentic) : "–"}</td><td>{baseline ? get(baseline) : "–"}</td></tr>)}</tbody>
      </table>
    </Card>
  );
}

function Section({ title, children, actions }: { title: string; children: ReactNode; actions?: ReactNode }) {
  return <section className="mt-10"><div className="mb-4 flex flex-wrap items-center justify-between gap-3"><h2 className="text-lg font-semibold">{title}</h2>{actions}</div><div className="space-y-5">{children}</div></section>;
}

export default function AnalyticsPage() {
  const overview = useAsync(api.overview);
  const system = useAsync(api.system);
  const evaluation = useAsync(api.evaluation, [], (e) => e.evaluation?.status === "running", 4000);
  const job = evaluation.data?.evaluation;
  const comparison = useAsync(api.comparison, [job?.completed, job?.status]);
  const [error, setError] = useState("");
  const [web, setWeb] = useState(false);
  const o = overview.data;
  const { agentic, baseline } = comparison.data?.systems ?? {};
  const running = job?.status === "running";
  const categories = Object.keys({ ...agentic?.by_category, ...baseline?.by_category });
  const both = [{ key: "agentic", name: "Agentic RAG", color: AGENT }, { key: "baseline", name: "Baseline", color: BASE }].filter((s) => comparison.data?.systems[s.key as "agentic"]);
  const act = async (work: () => Promise<unknown>) => { setError(""); try { await work(); evaluation.reload(); } catch (e) { setError((e as Error).message); } };
  const seconds = (ms?: number | null) => (ms == null ? null : Math.round(ms / 100) / 10);
  const single = (color: string, name: string) => [{ key: "value", name, color }];

  return (
    <>
      <PageHeader title="Analytics">{embedded ? "Calculated from your questions in this browser." : "Calculated from the runs stored on this machine."}</PageHeader>
      {(overview.error || error) && <Notice>{overview.error || error}</Notice>}
      {o && (
        <div className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border bg-line md:grid-cols-4">
          <Tile label="Research requests" value={number(o.total_requests)} note={`${o.successful} answered`} />
          <Tile label="Average time" value={o.total_requests ? duration(o.avg_latency_ms) : "–"} />
          <Tile label="Searches per request" value={o.avg_tool_calls.toFixed(1)} note={`${o.avg_retries.toFixed(2)} retries`} />
          <Tile label="Tokens processed" value={number(o.total_tokens)} note={`API spend $${o.estimated_cost_usd.toFixed(2)}`} />
        </div>
      )}
      {o && o.total_requests > 0 && (
        <Section title="Your research">
          <div className="grid gap-5 lg:grid-cols-3">
            <div className="min-w-0 lg:col-span-3"><Chart title="Time per request" note="Most recent 30" format={inTime} axisFormat={(n) => `${n} s`} series={single(AGENT, "Time")} rows={o.history.map((h) => ({ name: when(h.created_at), value: seconds(h.duration_ms) }))} /></div>
            <div className="min-w-0 lg:col-span-2"><Chart title="Evidence by source" format={number} series={single(AGENT, "Passages and results")} colorBy={(r) => String(r.color)} rows={Object.entries(o.source_distribution).map(([k, v]) => ({ name: SOURCE_LABEL[k as "web"], value: v, color: SOURCE_COLOR[k] }))} /></div>
            <Chart title="Retries per request" format={number} series={single(AGENT, "Requests")} rows={Object.entries(o.retry_distribution).sort(([a], [b]) => +a - +b).map(([k, v]) => ({ name: k === "1" ? "1 retry" : `${k} retries`, value: v }))} />
          </div>
        </Section>
      )}
{system.data?.engine === "full" && <Section title="Agentic RAG and baseline" actions={
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-sm text-muted"><input type="checkbox" className="size-4 accent-(--accent)" checked={web} disabled={running} onChange={(e) => setWeb(e.target.checked)} /> Include web questions</label>
          {running ? <Button variant="danger" size="sm" onClick={() => act(api.stopEvaluation)}>Stop evaluation</Button> : <Button size="sm" onClick={() => act(() => api.evaluate({ system: "both", web }))}>Run evaluation</Button>}
        </div>}>
        {running && <Notice tone="accent">Evaluating: {job.completed} of {job.total} runs finished. On a laptop CPU the full set can take over an hour. You can leave this page.</Notice>}
        {job && !running && job.error && <Notice tone="warn">{job.error}</Notice>}
        {!agentic && !baseline ? (
          !running && <Card><Empty title="No evaluation yet">The evaluation asks reviewed questions about the sample files to both systems and scores the answers against known facts. Load the samples first.</Empty></Card>
        ) : (
          <>
            <p className="text-sm text-muted">{comparison.data?.created_at && `Evaluated ${when(comparison.data.created_at)} with ${comparison.data.config?.model}. `}{!!comparison.data?.skipped?.length && `${plural(comparison.data.skipped.length, "web question")} skipped.`}</p>
            <Scores agentic={agentic} baseline={baseline} />
            <Chart title="Answer accuracy by question type" format={percent} series={both} rows={categories.map((c) => ({ name: CATEGORY[c] ?? c, agentic: agentic?.by_category[c]?.accuracy ?? null, baseline: baseline?.by_category[c]?.accuracy ?? null }))} />
            <div className="grid gap-5 lg:grid-cols-2">
              <Chart title="Average time by question type" format={inTime} axisFormat={(n) => `${n} s`} series={both} rows={categories.map((c) => ({ name: CATEGORY[c] ?? c, agentic: seconds(agentic?.by_category[c]?.latency_ms), baseline: seconds(baseline?.by_category[c]?.latency_ms) }))} />
              <Chart title="Compute per question" note="Average tokens. Local models have no API price, so tokens stand in for cost." format={(n) => number(Math.round(n))} series={[{ key: "value", name: "Tokens", color: AGENT }]} colorBy={(r) => String(r.color)}
                rows={[...(agentic ? [{ name: "Agentic RAG", value: agentic.tokens, color: AGENT }] : []), ...(baseline ? [{ name: "Baseline", value: baseline.tokens, color: BASE }] : [])]} />
            </div>
          </>
        )}
        {!!evaluation.data?.results.length && (
          <details><summary className="text-sm font-medium">Every evaluated question ({evaluation.data.results.length})</summary>
            <Card className="mt-3 overflow-x-auto"><table className="data-table">
              <thead><tr>{["Question", "Type", "System", "Accuracy", "Time", "Retries"].map((h) => <th key={h} scope="col">{h}</th>)}</tr></thead>
              <tbody>{evaluation.data.results.map((r) => <tr key={r.question_id + r.system}><td className="min-w-64">{r.run_id ? <Link to={`/runs/${r.run_id}`} className="hover:text-accent">{r.question}</Link> : r.question}</td><td>{CATEGORY[r.category]}</td><td>{r.system === "agentic" ? "Agentic" : "Baseline"}</td><td><Badge tone={r.accuracy === 1 ? "good" : r.accuracy > 0 ? "warn" : "bad"}>{percent(r.accuracy)}</Badge></td><td>{duration(r.latency_ms)}</td><td>{r.retries}</td></tr>)}</tbody>
            </table></Card></details>
        )}
      </Section>}
    </>
  );
}
