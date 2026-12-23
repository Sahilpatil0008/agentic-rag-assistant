import { Search, Trash2 } from "lucide-react";
import { useDeferredValue, useState } from "react";
import { Link } from "react-router-dom";
import { Badge, Button, Card, Dialog, Empty, Input, Notice, PageHeader } from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import type { RunSummary } from "../types";
import { STATUS, duration, isActive, plural, when } from "../utils/format";

export default function HistoryPage() {
  const [q, setQ] = useState("");
  const query = useDeferredValue(q);
  const [older, setOlder] = useState<RunSummary[]>([]);
  const [target, setTarget] = useState<RunSummary | null>(null);
  const { data, error, reload, setError } = useAsync(() => { setOlder([]); return api.runs(query); }, [query], (runs) => runs.some((r) => isActive(r.status)), 4000);
  const runs = [...(data ?? []), ...older];

  const remove = async () => {
    if (!target) return;
    try { await api.deleteRun(target.id); setTarget(null); reload(); } catch (e) { setTarget(null); setError((e as Error).message); }
  };
  return (
    <>
      <PageHeader title="Research history">Each run keeps its answer, evidence and full trace.</PageHeader>
      <div className="relative mb-4 max-w-md">
        <Search size={16} className="absolute top-3 left-3 text-muted" aria-hidden />
        <Input type="search" aria-label="Search questions" placeholder="Search questions" className="pl-9" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      {error && <div className="mb-4"><Notice>{error}</Notice></div>}
      <Card>
        {data && !runs.length && <Empty title={q ? "No questions match that search" : "No research yet"} action={!q && <Link to="/" className="font-medium text-accent hover:underline">Ask your first question</Link>} />}
        <ul className="divide-y">
          {runs.map((r) => (
            <li key={r.id} className="flex items-center gap-2 pr-3 hover:bg-raised">
              <Link to={`/runs/${r.id}`} className="flex min-w-0 flex-1 flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3.5">
                <span className="min-w-0 flex-1 basis-64"><span className="block text-[0.9375rem] font-medium wrap-anywhere">{r.question}</span>
                  <span className="text-xs text-muted">{when(r.created_at)}, {duration(r.duration_ms)}, {plural(r.tool_calls, "search").replace("searchs", "searches")}{r.retries > 0 && `, ${r.retries === 1 ? "1 retry" : `${r.retries} retries`}`}{r.system === "baseline" && ", baseline"}</span></span>
                <Badge tone={STATUS[r.status].tone}>{STATUS[r.status].label}</Badge>
              </Link>
              <Button variant="ghost" size="icon" aria-label={`Delete: ${r.question}`} disabled={isActive(r.status)} onClick={() => setTarget(r)}><Trash2 size={15} /></Button>
            </li>
          ))}
        </ul>
      </Card>
      {data && runs.length > 0 && runs.length % 50 === 0 && <div className="mt-4 text-center"><Button onClick={async () => setOlder([...older, ...(await api.runs(query, runs.length))])}>Load older research</Button></div>}
      {target && (
        <Dialog title="Delete this research?" onClose={() => setTarget(null)}>
          <p className="text-sm">The answer, evidence and trace for "{target.question}" will be removed. This cannot be undone.</p>
          <div className="mt-5 flex justify-end gap-2"><Button onClick={() => setTarget(null)}>Keep it</Button><Button variant="danger" onClick={remove}>Delete research</Button></div>
        </Dialog>
      )}
    </>
  );
}
