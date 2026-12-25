import { Check, Download } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Badge, Button, Card, Input, Meter, Notice, PageHeader } from "../components/ui";
import { usePreferences } from "../context/PreferencesContext";
import { useAsync } from "../hooks/useAsync";
import { api, pullModel } from "../services/api";
import { embedded } from "../services/transport";
import type { Limits } from "../types";
import { bytes, number } from "../utils/format";

const FIELDS: { key: keyof Limits; label: string; help: string; min: number; max: number }[] = [
  { key: "max_sub_questions", label: "Sub-questions", help: "Most parts a question is split into", min: 1, max: 8 },
  { key: "max_retries", label: "Retries", help: "Per sub-question, when evidence is weak", min: 0, max: 4 },
  { key: "max_retrieval_ops", label: "Searches", help: "Total for one request", min: 1, max: 40 },
  { key: "top_k", label: "Passages per search", help: "More context, slower answers", min: 1, max: 12 },
  { key: "max_llm_calls", label: "Model calls", help: "Total for one request", min: 0, max: 80 },
  { key: "token_budget", label: "Token budget", help: "Total for one request", min: 0, max: 500000 },
  { key: "timeout_s", label: "Time limit (seconds)", help: "Research stops, then the answer is written", min: 10, max: 3600 },
];

function Panel({ title, note, children, action }: { title: string; note?: string; children: ReactNode; action?: ReactNode }) {
  return <Card className="p-5"><div className="mb-4 flex items-start justify-between gap-4"><div><h2 className="font-semibold">{title}</h2>{note && <p className="text-sm text-muted">{note}</p>}</div>{action}</div>{children}</Card>;
}

function RequiredModel({ name, role, installed, reachable, onDone }: { name: string; role: string; installed: boolean; reachable: boolean; onDone: () => void }) {
  const [progress, setProgress] = useState<{ status: string; fraction: number | null } | null>(null);
  const [error, setError] = useState("");
  const pull = async () => {
    setError(""); setProgress({ status: "Starting", fraction: null });
    try { await pullModel(name, (status, fraction) => setProgress({ status, fraction })); } catch (e) { setError((e as Error).message); }
    setProgress(null); onDone();
  };
  return (
    <li className="py-3 first:pt-0 last:pb-0">
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0"><p className="truncate font-mono text-sm">{name}</p><p className="text-xs text-muted">{role}</p></div>
        {installed ? <Badge tone="good"><Check size={12} aria-hidden /> Installed</Badge> : <Button size="sm" variant="primary" disabled={!reachable || !!progress} onClick={pull}><Download size={14} aria-hidden /> {progress ? "Downloading" : "Download"}</Button>}
      </div>
      {progress && <div className="mt-2"><Meter value={progress.fraction ?? 0} label="Download progress" /><p className="mt-1 truncate text-xs text-muted">{progress.status}{progress.fraction !== null && `, ${Math.round(progress.fraction * 100)}%`}</p></div>}
      {error && <div className="mt-2"><Notice>{error}</Notice></div>}
    </li>
  );
}

export default function SettingsPage() {
  const { prefs, update } = usePreferences();
  const { data: s, error, reload } = useAsync(api.system);
  if (!s) return <><PageHeader title="Settings" />{error && <Notice action={<Button size="sm" onClick={reload}>Try again</Button>}>{error}</Notice>}</>;
  const { models } = s;
  const fast = s.engine === "fast";
  const choices = models.installed.filter((m) => !m.name.includes("embed"));
  const setLimit = (key: keyof Limits, raw: string, min: number, max: number) => {
    const { [key]: _, ...rest } = prefs.limits;
    update({ limits: raw === "" ? rest : { ...rest, [key]: Math.min(max, Math.max(min, Math.round(Number(raw)))) } });
  };
  return (
    <>
      <PageHeader title="Settings" />
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Panel title="Local models" note={fast ? "Two small trained models that run inside this app. No API key is used anywhere." : "Served by Ollama on this machine. No API key is used anywhere."}>
          {models.error && <div className="mb-4"><Notice tone="warn" action={<Button size="sm" onClick={reload}>Check again</Button>}>{models.error}</Notice></div>}
          <ul className="divide-y">{models.required.map((m) => <RequiredModel key={m.name} {...m} reachable={models.reachable} onDone={reload} />)}</ul>
          {!fast && choices.length > 0 && (
            <label className="mt-5 block border-t pt-4 text-sm font-medium">Model for research
              <select value={prefs.model ?? ""} onChange={(e) => update({ model: e.target.value || null })} className="mt-1.5 h-10 w-full rounded-lg border border-line-strong bg-surface px-3 text-sm font-normal">
                <option value="">Default ({models.required[0].name})</option>
                {choices.map((m) => <option key={m.name} value={m.name}>{m.name} {m.parameters && `(${m.parameters}, ${bytes(m.size)})`}</option>)}
              </select>
              <span className="mt-1 block text-xs font-normal text-muted">Larger models reason better and run slower. Add more with "ollama pull".</span>
            </label>
          )}
        </Panel>
        <Panel title="Limits for each request" note="Leave a field empty to use the default." action={Object.keys(prefs.limits).length > 0 && <Button size="sm" onClick={() => update({ limits: {} })}>Reset</Button>}>
          <div className="grid gap-4 sm:grid-cols-2">
            {FIELDS.filter((f) => !fast || f.key !== "token_budget").map((f) => (
              <label key={f.key} className="text-sm font-medium">{f.label}
                <Input key={String(prefs.limits[f.key])} type="number" inputMode="numeric" min={f.min} max={f.max} className="mt-1 font-normal" placeholder={number(s.limits[f.key])} defaultValue={prefs.limits[f.key] ?? ""} onBlur={(e) => setLimit(f.key, e.target.value, f.min, f.max)} />
                <span className="mt-1 block text-xs font-normal text-muted">{f.help}</span>
              </label>
            ))}
          </div>
        </Panel>
        <Panel title="System" note="Set by the server's environment file.">
          <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
            {([["Database", s.database], ["Web search", s.web_search], ["Reranker", `${s.reranker.name}: ${s.reranker.status}`], ["Evidence threshold", s.evidence_threshold],
              ["Passage size", `${s.chunk_size} characters, ${s.chunk_overlap} overlap`], ["Largest file", `${s.max_document_mb} MB`]] as [string, string | number][]).map(([k, v]) => <div key={k} className="contents"><dt className="text-muted">{k}</dt><dd className="text-right wrap-anywhere">{v}</dd></div>)}
          </dl>
        </Panel>
        {fast && <Panel title="How answers are made"><p className="text-sm leading-relaxed text-muted">This server uses the fast engine. It finds the sentence or calculates the number that answers your question and quotes it, so answers take seconds. It does not write text of its own: for explanations and comparisons, run the full version on your computer.</p></Panel>}
        <Panel title="Privacy"><p className="text-sm leading-relaxed text-muted">{embedded && "This is a public demo. Other visitors cannot see your files or questions here, but do not upload anything confidential. "}Your files, questions and answers stay on {embedded ? "this server" : "this machine"}. The one exception is web search: when you turn it on, search queries go to {s.web_search}, and the pages found are downloaded. It is off by default.</p></Panel>
      </div>
    </>
  );
}
