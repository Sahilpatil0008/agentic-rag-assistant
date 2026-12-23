import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import Composer from "../components/Composer";
import { Badge, Button, Notice } from "../components/ui";
import { usePreferences } from "../context/PreferencesContext";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import { STATUS, plural, when } from "../utils/format";

const EXAMPLES = [
  "Which region sold the most units in Q1 2026, and who manages that region?",
  "Which supplier had a factory fire, and what warranty do its office chairs carry?",
  "What are the details of order 1001?",
  "Who has to approve a discount larger than 15 percent?",
];

export default function HomePage() {
  const { options } = usePreferences();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const system = useAsync(api.system);
  const documents = useAsync(api.documents, [], (d) => d.some((x) => ["pending", "indexing"].includes(x.status)));
  const recent = useAsync(() => api.runs());
  const indexed = documents.data?.filter((d) => d.status === "indexed") ?? [];
  const hasSamples = indexed.some((d) => d.filename === "operations_handbook.docx");

  const start = async (question: string) => {
    setBusy(true); setError("");
    try {
      navigate(`/runs/${(await api.startRun(question, options)).run_id}`);
    } catch (e) { setError((e as Error).message); setBusy(false); }
  };
  const loadSamples = async () => {
    try { await api.loadSamples(); documents.reload(); } catch (e) { setError((e as Error).message); }
  };

  return (
    <div className="mx-auto max-w-3xl space-y-8 pt-4 lg:pt-14">
      <div>
        <h1 className="font-serif text-4xl font-semibold tracking-tight text-balance lg:text-5xl">What do you want to find out?</h1>
        <p className="mt-3 text-muted">Ask about your files. You see each search, how the evidence was graded, and the exact passage behind every claim.</p>
      </div>
      {system.data && !system.data.models.ready && (
        <Notice tone="warn" action={<Link to="/settings" className="font-semibold underline">Set up models</Link>}>
          {system.data.models.error || "The local models are not installed yet."}
        </Notice>
      )}
      {(error || system.error) && <Notice>{error || system.error}</Notice>}
      <Composer onSubmit={start} busy={busy} placeholder="Ask a question about your documents and data" />
      {documents.data && indexed.length === 0 && (
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-dashed border-line-strong p-5">
          <div>
            <p className="font-medium">{documents.data.length ? "Indexing your files" : "Your knowledge base is empty"}</p>
            <p className="text-sm text-muted">{documents.data.length ? "You can ask questions as soon as the first file is ready." : "Add your own files, or try the sample company documents."}</p>
          </div>
          {!documents.data.length && <div className="flex gap-2"><Button onClick={loadSamples}>Load samples</Button><Button variant="primary" onClick={() => navigate("/knowledge")}>Add files</Button></div>}
        </div>
      )}
      {hasSamples && (
        <section aria-label="Example questions">
          <h2 className="mb-2 text-sm font-semibold">Try an example</h2>
          <ul className="divide-y rounded-xl border bg-surface">
            {EXAMPLES.map((q) => <li key={q}><button type="button" disabled={busy} onClick={() => start(q)} className="w-full px-4 py-3 text-left text-[0.9375rem] hover:text-accent">{q}</button></li>)}
          </ul>
        </section>
      )}
      {!!recent.data?.length && (
        <section aria-label="Recent research">
          <div className="mb-2 flex items-baseline justify-between"><h2 className="text-sm font-semibold">Recent</h2><span className="text-xs text-muted">{plural(indexed.length, "file")} indexed</span></div>
          <ul className="divide-y rounded-xl border bg-surface">
            {recent.data.slice(0, 4).map((r) => (
              <li key={r.id}><Link to={`/runs/${r.id}`} className="flex items-center justify-between gap-4 px-4 py-3 hover:text-accent">
                <span className="min-w-0"><span className="block truncate text-[0.9375rem]">{r.question}</span><span className="text-xs text-muted">{when(r.created_at)}</span></span>
                <Badge tone={STATUS[r.status].tone}>{STATUS[r.status].label}</Badge>
              </Link></li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
