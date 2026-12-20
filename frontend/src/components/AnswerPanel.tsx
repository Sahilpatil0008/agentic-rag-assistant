import { useMemo, useState } from "react";
import { Check, Copy, Download, AlertTriangle, ShieldCheck } from "lucide-react";
import type { Citation, Verification } from "../types";

/** Minimal markdown renderer: ## headings, paragraphs, bold, citation chips. */
function renderInline(text: string, onCite: (id: string) => void) {
  const parts = text.split(/(\[[0-9a-f]{8}\]|\*\*[^*]+\*\*)/g);
  return parts.map((p, i) => {
    const cite = p.match(/^\[([0-9a-f]{8})\]$/);
    if (cite) {
      return (
        <button
          key={i}
          onClick={() => onCite(cite[1])}
          className="mx-0.5 inline-flex items-center rounded bg-sky-100 px-1.5 py-0.5 align-super text-[10px] font-bold text-sky-700 hover:bg-sky-200 dark:bg-sky-950 dark:text-sky-300 dark:hover:bg-sky-900"
          title="Show source"
        >
          {cite[1].slice(0, 4)}
        </button>
      );
    }
    if (p.startsWith("**") && p.endsWith("**")) {
      return (
        <strong key={i} className="font-semibold">
          {p.slice(2, -2)}
        </strong>
      );
    }
    return <span key={i}>{p}</span>;
  });
}

function renderMarkdown(md: string, onCite: (id: string) => void) {
  const blocks = md.split(/\n\n+/);
  return blocks.map((block, i) => {
    const b = block.trim();
    if (b.startsWith("## ")) {
      return (
        <h2 key={i} className="mb-2 mt-4 text-lg font-bold first:mt-0">
          {renderInline(b.slice(3), onCite)}
        </h2>
      );
    }
    if (b.startsWith("# ")) {
      return (
        <h1 key={i} className="mb-2 mt-4 text-xl font-bold first:mt-0">
          {renderInline(b.slice(2), onCite)}
        </h1>
      );
    }
    if (b.startsWith("---")) {
      return <hr key={i} className="my-3 border-zinc-200 dark:border-zinc-800" />;
    }
    if (b.startsWith("*") && b.endsWith("*")) {
      return (
        <p key={i} className="text-xs italic text-zinc-500">
          {renderInline(b.slice(1, -1), onCite)}
        </p>
      );
    }
    if (b.startsWith("- ") || b.startsWith("* ")) {
      return (
        <ul key={i} className="mb-3 list-disc space-y-1 pl-5 text-sm">
          {b.split("\n").map((li, j) => (
            <li key={j}>{renderInline(li.replace(/^[-*]\s+/, ""), onCite)}</li>
          ))}
        </ul>
      );
    }
    return (
      <p key={i} className="mb-3 text-sm leading-relaxed">
        {renderInline(b, onCite)}
      </p>
    );
  });
}

interface Props {
  answer: string;
  status: string;
  citations: Citation[];
  verification?: Verification | null;
  question: string;
  trace: unknown[];
  metrics?: {
    tokens: number;
    cost_usd: number;
    tool_calls: number;
    retries: number;
    duration_ms?: number;
  } | null;
}

export default function AnswerPanel({
  answer,
  status,
  citations,
  verification,
  question,
  trace,
  metrics,
}: Props) {
  const [copied, setCopied] = useState(false);
  const [focusId, setFocusId] = useState<string | null>(null);

  const grouped = useMemo(() => {
    const seen = new Map<string, Citation>();
    for (const c of citations) if (!seen.has(c.id.slice(0, 8))) seen.set(c.id.slice(0, 8), c);
    return [...seen.entries()];
  }, [citations]);

  const copy = async () => {
    await navigator.clipboard.writeText(answer);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  const exportReport = () => {
    const lines = [
      "# Research Report",
      "",
      `**Question:** ${question}`,
      `**Status:** ${status}`,
      metrics
        ? `**Metrics:** ${metrics.tokens} tokens · $${metrics.cost_usd.toFixed(4)} · ${metrics.tool_calls} tool calls · ${metrics.retries} retries · ${metrics.duration_ms ?? "?"} ms`
        : "",
      "",
      "## Answer",
      "",
      answer,
      "",
      "## Sources",
      "",
      ...grouped.map(
        ([id, c], i) =>
          `${i + 1}. [${id}] (${c.source_type}) ${c.source_name}${
            c.page_number ? ` p.${c.page_number}` : ""
          } — ${c.source_ref}`,
      ),
      "",
      "## Execution Trace",
      "",
      ...(Array.isArray(trace) ? trace : []).map((t) => {
        const s = t as { step: number; node: string; action: string };
        return `${s.step}. ${s.node}: ${s.action}`;
      }),
    ].filter((l) => l !== undefined);
    const blob = new Blob([lines.join("\n")], { type: "text/markdown" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `research-report-${new Date().toISOString().slice(0, 10)}.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const insufficient = /could not find sufficient evidence/i.test(answer);

  return (
    <div className="rounded-xl border border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900">
      <div className="flex items-center justify-between border-b border-zinc-200 px-4 py-3 dark:border-zinc-800">
        <div className="flex items-center gap-2">
          <h3 className="text-sm font-semibold">Final Answer</h3>
          {status === "insufficient" || insufficient ? (
            <span className="flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-700 dark:bg-amber-950 dark:text-amber-300">
              <AlertTriangle size={10} /> INSUFFICIENT EVIDENCE
            </span>
          ) : verification?.verified ? (
            <span className="flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">
              <ShieldCheck size={10} /> VERIFIED
            </span>
          ) : null}
          {verification && typeof verification.evidence_coverage === "number" && (
            <span className="text-[11px] text-zinc-500">
              coverage {(verification.evidence_coverage * 100).toFixed(0)}%
            </span>
          )}
        </div>
        <div className="flex gap-1">
          <button
            onClick={copy}
            className="flex items-center gap-1 rounded-md px-2 py-1.5 text-xs text-zinc-600 hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800"
          >
            {copied ? <Check size={13} /> : <Copy size={13} />} {copied ? "Copied" : "Copy"}
          </button>
          <button
            onClick={exportReport}
            className="flex items-center gap-1 rounded-md px-2 py-1.5 text-xs text-zinc-600 hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800"
          >
            <Download size={13} /> Export
          </button>
        </div>
      </div>

      <div className="px-4 py-4 text-zinc-800 dark:text-zinc-200">
        {answer ? renderMarkdown(answer, setFocusId) : <p className="text-sm text-zinc-500">No answer yet.</p>}
      </div>

      {grouped.length > 0 && (
        <div className="border-t border-zinc-200 px-4 py-3 dark:border-zinc-800">
          <h4 className="mb-2 text-xs font-bold uppercase tracking-wide text-zinc-500">
            Sources ({grouped.length})
          </h4>
          <ul className="space-y-2">
            {grouped.map(([id, c], i) => (
              <li
                key={id}
                onClick={() => setFocusId(id === focusId ? null : id)}
                className={`cursor-pointer rounded-md border p-2 text-xs transition-colors ${
                  focusId === id
                    ? "border-sky-400 bg-sky-50 dark:border-sky-600 dark:bg-sky-950"
                    : "border-zinc-200 hover:border-zinc-300 dark:border-zinc-800 dark:hover:border-zinc-700"
                }`}
              >
                <div className="flex items-center gap-2">
                  <span className="rounded bg-zinc-100 px-1.5 py-0.5 font-mono font-bold dark:bg-zinc-800">
                    {i + 1}. {id}
                  </span>
                  <span
                    className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                      c.source_type === "document"
                        ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300"
                        : c.source_type === "web"
                          ? "bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300"
                          : "bg-teal-100 text-teal-700 dark:bg-teal-950 dark:text-teal-300"
                    }`}
                  >
                    {c.source_type}
                  </span>
                  <span className="font-medium">{c.source_name}</span>
                  {c.page_number != null && (
                    <span className="text-zinc-400">p. {c.page_number}</span>
                  )}
                </div>
                <p className="mt-1 line-clamp-2 text-zinc-500 dark:text-zinc-400">{c.snippet}</p>
                <p className="mt-1 truncate font-mono text-[10px] text-zinc-400" title={c.source_ref}>
                  {c.source_ref}
                </p>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
