import { useEffect, useRef, useState } from "react";
import { Upload, Trash2, FileText, Loader2, CheckCircle2, XCircle } from "lucide-react";
import { api } from "../services/api";
import type { DocumentItem } from "../types";

export default function KnowledgeBasePage() {
  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [uploading, setUploading] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  const load = () => {
    api
      .listDocuments()
      .then(setDocs)
      .catch((e) => setErr(String(e.message || e)));
  };
  useEffect(load, []);

  const upload = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setUploading(true);
    setMsg("");
    setErr("");
    for (const file of Array.from(files)) {
      try {
        const doc = await api.uploadDocument(file);
        setMsg(
          `${doc.filename}: ${doc.status === "indexed" ? `indexed (${doc.chunk_count} chunks)` : doc.status}` +
            (doc.error ? ` — ${doc.error}` : ""),
        );
      } catch (e) {
        setErr(`${file.name}: ${e instanceof Error ? e.message : String(e)}`);
      }
    }
    setUploading(false);
    load();
    if (fileRef.current) fileRef.current.value = "";
  };

  const remove = async (id: string) => {
    try {
      await api.deleteDocument(id);
      load();
    } catch (e) {
      setErr(String(e instanceof Error ? e.message : e));
    }
  };

  return (
    <div className="mx-auto h-full max-w-4xl space-y-4 overflow-y-auto pr-1">
      <div
        onClick={() => fileRef.current?.click()}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          upload(e.dataTransfer.files);
        }}
        className="cursor-pointer rounded-xl border-2 border-dashed border-zinc-300 bg-white p-8 text-center transition hover:border-sky-400 dark:border-zinc-700 dark:bg-zinc-900 dark:hover:border-sky-600"
      >
        {uploading ? (
          <Loader2 className="mx-auto mb-2 animate-spin text-sky-500" />
        ) : (
          <Upload className="mx-auto mb-2 text-zinc-400" />
        )}
        <p className="text-sm font-medium">
          {uploading ? "Indexing…" : "Drop files here or click to upload"}
        </p>
        <p className="mt-1 text-xs text-zinc-400">PDF, DOCX, TXT, CSV · max 20 MB</p>
        <input
          ref={fileRef}
          type="file"
          multiple
          accept=".pdf,.docx,.txt,.csv"
          className="hidden"
          onChange={(e) => upload(e.target.files)}
        />
      </div>

      {msg && (
        <p className="rounded-md bg-emerald-50 px-3 py-2 text-xs text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">
          {msg}
        </p>
      )}
      {err && (
        <p className="rounded-md bg-red-50 px-3 py-2 text-xs text-red-600 dark:bg-red-950 dark:text-red-300">
          {err}
        </p>
      )}

      <div className="overflow-hidden rounded-xl border border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900">
        <div className="border-b border-zinc-200 px-4 py-3 dark:border-zinc-800">
          <h3 className="text-sm font-semibold">Indexed Documents ({docs.length})</h3>
        </div>
        {docs.length === 0 ? (
          <p className="p-6 text-center text-sm text-zinc-400">
            No documents yet. Upload files to build the knowledge base.
          </p>
        ) : (
          <ul>
            {docs.map((d) => (
              <li
                key={d.id}
                className="flex items-center gap-3 border-b border-zinc-100 px-4 py-3 last:border-0 dark:border-zinc-800/60"
              >
                <FileText size={16} className="shrink-0 text-zinc-400" />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium">{d.filename}</p>
                  <p className="text-[11px] text-zinc-400">
                    {d.file_type.toUpperCase()} · {d.chunk_count} chunks ·{" "}
                    <span className="font-mono">{d.id.slice(0, 8)}</span>
                  </p>
                  {d.error && <p className="text-[11px] text-red-500">{d.error}</p>}
                </div>
                {d.status === "indexed" ? (
                  <span className="flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">
                    <CheckCircle2 size={10} /> INDEXED
                  </span>
                ) : d.status === "failed" ? (
                  <span className="flex items-center gap-1 rounded-full bg-red-100 px-2 py-0.5 text-[10px] font-bold text-red-700 dark:bg-red-950 dark:text-red-300">
                    <XCircle size={10} /> FAILED
                  </span>
                ) : (
                  <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-700 dark:bg-amber-950 dark:text-amber-300">
                    {d.status.toUpperCase()}
                  </span>
                )}
                <button
                  onClick={() => remove(d.id)}
                  className="rounded-md p-1.5 text-zinc-400 transition hover:bg-red-50 hover:text-red-500 dark:hover:bg-red-950"
                  title="Delete document"
                >
                  <Trash2 size={14} />
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
