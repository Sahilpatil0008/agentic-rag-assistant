import clsx from "clsx";
import { Table2, Trash2, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { Badge, Button, Card, DataTable, Dialog, Empty, Notice, PageHeader } from "../components/ui";
import { usePreferences } from "../context/PreferencesContext";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import { embedded } from "../services/transport";
import type { DocumentItem } from "../types";
import { bytes, number, plural, when } from "../utils/format";

const busy = (d: DocumentItem) => d.status === "pending" || d.status === "indexing";

function DocumentDialog({ id, title, onClose }: { id: string; title: string; onClose: () => void }) {
  const { data, error } = useAsync(() => api.document(id), [id]);
  return (
    <Dialog title={title} onClose={onClose} wide>
      {error && <Notice>{error}</Notice>}
      <ol className="space-y-4">{data?.chunks.map((c) => (
        <li key={c.chunk_index}><p className="mb-1 text-xs text-muted">Passage {c.chunk_index + 1}{c.page_number && `, page ${c.page_number}`}</p><p className="rounded-lg bg-raised p-3 text-sm whitespace-pre-line wrap-anywhere">{c.text}</p></li>))}
      </ol>
      {data && data.chunk_count > data.chunks.length && <p className="mt-4 text-sm text-muted">Showing the first {data.chunks.length} of {number(data.chunk_count)} passages.</p>}
    </Dialog>
  );
}

function DatasetDialog({ table, onClose }: { table: string; onClose: () => void }) {
  const { data, error } = useAsync(() => api.preview(table), [table]);
  return <Dialog title={table} onClose={onClose} wide>{error && <Notice>{error}</Notice>}{data && <><DataTable {...data} /><p className="mt-3 text-xs text-muted">First {plural(data.rows.length, "row")}.</p></>}</Dialog>;
}

export default function KnowledgePage() {
  const { data, error, reload, setError } = useAsync(api.documents, [], (d) => d.some(busy));
  const { prefs, update } = usePreferences();
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [notice, setNotice] = useState("");
  const [viewing, setViewing] = useState<DocumentItem | null>(null);
  const [table, setTable] = useState("");
  const [target, setTarget] = useState<DocumentItem | null>(null);
  const ids = data?.filter((d) => d.status === "indexed").map((d) => d.id) ?? [];
  const selected = (d: DocumentItem) => !prefs.documentIds || prefs.documentIds.includes(d.id);

  const upload = async (files: File[]) => {
    setUploading(true); setNotice(""); setError("");
    const problems: string[] = [], duplicates: string[] = [];
    for (const f of files) {
      try { if ((await api.upload(f)).duplicate) duplicates.push(f.name); } catch (e) { problems.push(`${f.name}: ${(e as Error).message}`); }
      void reload();
    }
    if (problems.length) setError(problems.join(" "));
    if (duplicates.length) setNotice(`Already in your knowledge base: ${duplicates.join(", ")}.`);
    setUploading(false);
  };
  /** Limit research to chosen files. A file's tables follow its selection. */
  const toggle = (d: DocumentItem) => {
    const now = (prefs.documentIds ?? ids).filter((x) => ids.includes(x));
    const next = now.includes(d.id) ? now.filter((x) => x !== d.id) : [...now, d.id];
    if (!next.length) { setNotice("Keep at least one file selected."); return; }
    const all = next.length === ids.length;
    update({ documentIds: all ? null : next, datasets: all ? null : data!.filter((x) => next.includes(x.id)).flatMap((x) => x.datasets.map((t) => t.table_name)) });
  };
  const remove = async () => {
    if (!target) return;
    try {
      await api.deleteDocument(target.id);
      if (prefs.documentIds) update({ documentIds: null, datasets: null });
    } catch (e) { setError((e as Error).message); }
    setTarget(null); reload();
  };

  return (
    <>
      <PageHeader title="Knowledge base" actions={!embedded && <Button onClick={async () => { try { await api.loadSamples(); reload(); } catch (e) { setError((e as Error).message); } }}>Load samples</Button>}>
        Files are split into passages for search. Tables inside CSV, PDF and Word files also become a database you can ask questions about.
      </PageHeader>
      <div onDragOver={(e) => { e.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); void upload([...e.dataTransfer.files]); }}
        className={clsx("mb-5 flex flex-wrap items-center justify-between gap-4 rounded-xl border border-dashed p-5 transition", dragging ? "border-accent bg-accent-soft" : "border-line-strong")}>
        <div><p className="font-medium">Drop files here</p><p className="text-sm text-muted">PDF, Word, text, Markdown or CSV, up to {embedded ? "10 MB each. This is a public demo, so do not upload confidential files." : "25 MB each. Files never leave this machine."}</p></div>
        <input ref={input} type="file" multiple hidden accept=".pdf,.docx,.txt,.md,.csv" onChange={(e) => { void upload([...(e.target.files ?? [])]); e.target.value = ""; }} />
        <Button variant="primary" disabled={uploading} onClick={() => input.current?.click()}><Upload size={16} aria-hidden /> {uploading ? "Uploading" : "Choose files"}</Button>
      </div>
      <div className="mb-4 space-y-2 empty:hidden">{error && <Notice>{error}</Notice>}{notice && <Notice tone="accent">{notice}</Notice>}
        {prefs.documentIds && <Notice tone="accent" action={<Button size="sm" onClick={() => update({ documentIds: null, datasets: null })}>Use all files</Button>}>Research is limited to {plural(prefs.documentIds.length, "selected file")}.</Notice>}</div>
      <Card>
        {data?.length === 0 && <Empty title="No files yet">Add a file above, or load the samples to try the assistant.</Empty>}
        <ul className="divide-y">
          {data?.map((d) => (
            <li key={d.id} className="flex items-start gap-3 px-4 py-3.5">
              <input type="checkbox" className="mt-1 size-4 accent-(--accent)" checked={d.status === "indexed" && selected(d)} disabled={d.status !== "indexed"} onChange={() => toggle(d)} aria-label={`Use ${d.filename} in research`} title="Use in research" />
              <div className="min-w-0 flex-1">
                <button type="button" disabled={d.status !== "indexed"} onClick={() => setViewing(d)} className="text-left font-medium wrap-anywhere enabled:hover:text-accent">{d.filename}</button>
                <p className="text-xs text-muted">{bytes(d.file_size)}{d.page_count && `, ${plural(d.page_count, "page")}`}{d.status === "indexed" && `, ${plural(d.chunk_count, "passage")}`}, added {when(d.created_at)}</p>
                {d.error && <p className="mt-1 text-sm text-bad">{d.error}</p>}
                {d.datasets.map((t) => <button key={t.id} type="button" onClick={() => setTable(t.table_name)} className="mt-2 mr-2 inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs hover:border-accent hover:text-accent"><Table2 size={13} aria-hidden /> <span className="font-mono">{t.table_name}</span> <span className="whitespace-nowrap">{plural(t.row_count, "row")}</span></button>)}
              </div>
              {busy(d) ? <Badge tone="accent" className="working">{d.stage || "Waiting"}</Badge> : <Badge tone={d.status === "indexed" ? "good" : "bad"}>{d.status === "indexed" ? "Ready" : "Failed"}</Badge>}
              <Button variant="ghost" size="icon" className="-my-1.5" disabled={busy(d)} aria-label={`Delete ${d.filename}`} onClick={() => setTarget(d)}><Trash2 size={15} /></Button>
            </li>
          ))}
        </ul>
      </Card>
      {viewing && <DocumentDialog id={viewing.id} title={viewing.filename} onClose={() => setViewing(null)} />}
      {table && <DatasetDialog table={table} onClose={() => setTable("")} />}
      {target && (
        <Dialog title="Delete this file?" onClose={() => setTarget(null)}>
          <p className="text-sm">{target.filename}, its passages{target.datasets.length > 0 && " and its tables"} will be removed. Past research keeps the evidence it quoted.</p>
          <div className="mt-5 flex justify-end gap-2"><Button onClick={() => setTarget(null)}>Keep it</Button><Button variant="danger" onClick={remove}>Delete file</Button></div>
        </Dialog>
      )}
    </>
  );
}
