import { useMemo } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Evidence } from "../types";

/** Renders the Markdown answer. [n] markers become buttons that open the matching evidence. */
export default function Answer({ text, evidence, onCite, streaming }: {
  text: string; evidence: Evidence[]; onCite: (n: number) => void; streaming?: boolean;
}) {
  const byNumber = useMemo(() => new Map(evidence.map((e) => [e.citation_number, e])), [evidence]);
  // Citation markers become fragment links, which the `a` renderer below turns into buttons.
  const source = useMemo(() => text.replace(/ (?=\[\d)/g, "\u00a0").replace(/\[(\d+(?:\s*,\s*\d+)*)\](?!\()/g,
    (_, group: string) => group.split(",").map((n) => `[${n.trim()}](#cite-${n.trim()})`).join("")), [text]);
  return (
    <div className="answer" aria-busy={streaming}>
      <Markdown remarkPlugins={[remarkGfm]} components={{
        table: (p) => <div className="table-wrap overflow-x-auto rounded-lg border border-line"><table className="data-table">{p.children}</table></div>,
        img: () => null,
        a: ({ href, children }) => {
          const n = href?.startsWith("#cite-") ? Number(href.slice(6)) : null;
          if (n === null) return <a href={href} target="_blank" rel="noreferrer noopener" className="underline">{children}</a>;
          const item = byNumber.get(n);
          return (
            <button type="button" disabled={!item} onClick={() => onCite(n)} title={item ? `${item.source_name}${item.page_number ? `, page ${item.page_number}` : ""}` : "Source"}
              aria-label={`Source ${n}${item ? `: ${item.source_name}` : ""}`}
              className="mx-px inline-flex h-[1.15rem] min-w-[1.15rem] -translate-y-0.5 items-center justify-center rounded bg-accent-soft px-1 align-middle font-sans text-[0.6875rem] font-semibold text-accent transition hover:bg-accent hover:text-accent-ink">
              {n}
            </button>
          );
        },
      }}>{source}</Markdown>
      {streaming && <span className="working ml-0.5 inline-block h-[1em] w-[0.45em] translate-y-0.5 bg-accent" aria-hidden />}
    </div>
  );
}
