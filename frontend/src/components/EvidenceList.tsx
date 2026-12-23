import clsx from "clsx";
import { ChevronDown, ExternalLink } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { Evidence } from "../types";
import { SOURCE_COLOR, SOURCE_LABEL, percent, when } from "../utils/format";
import { Card, DataTable } from "./ui";

function Item({ item, active, defaultOpen }: { item: Evidence; active: number; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(!!defaultOpen);
  const ref = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (!active) return;
    setOpen(true);
    ref.current?.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }, [active]);
  const place = item.page_number ? `page ${item.page_number}` : item.source_type === "database" ? item.meta.files : item.source_type === "web" ? new URL(item.source_ref).hostname : "";
  return (
    <li ref={ref} className={clsx("transition-colors duration-500", active > 0 && "bg-accent-soft")}>
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-raised">
        <span className="flex size-6 shrink-0 items-center justify-center rounded text-xs font-semibold text-white dark:text-[#07211e]" style={{ background: SOURCE_COLOR[item.source_type] }}>{item.citation_number}</span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-medium">{item.source_name}</span>
          <span className="block truncate text-xs text-muted">{SOURCE_LABEL[item.source_type]}{place && `, ${place}`}</span>
        </span>
        <span className="text-xs text-muted tabular-nums" title="Evidence grade: relevance, coverage and source reliability">{percent(item.evidence_grade)}</span>
        <ChevronDown size={16} className={clsx("shrink-0 text-muted transition-transform", open && "rotate-180")} aria-hidden />
      </button>
      {open && (
        <div className="space-y-3 px-4 pb-4 pl-13 text-sm">
          {item.source_type === "database" ? (
            <>
              <pre className="overflow-x-auto rounded-lg bg-raised p-3 font-mono text-xs whitespace-pre-wrap">{item.source_ref}</pre>
              {item.meta.columns && item.meta.rows && <DataTable columns={item.meta.columns} rows={item.meta.rows} />}
            </>
          ) : <blockquote className="border-l-2 border-line-strong pl-3 leading-relaxed whitespace-pre-line wrap-anywhere">{item.text}</blockquote>}
          <p className="text-xs text-muted">
            Retrieved {when(item.retrieved_at)}, relevance {percent(item.retrieval_score)}
            {item.meta.published && `, published ${item.meta.published.slice(0, 10)}`}
            {item.source_type === "web" && <a href={item.source_ref} target="_blank" rel="noreferrer noopener" className="ml-2 inline-flex items-center gap-1 font-medium text-accent hover:underline">Open page <ExternalLink size={12} aria-hidden /></a>}
          </p>
        </div>
      )}
    </li>
  );
}

export default function EvidenceList({ evidence, focus }: { evidence: Evidence[]; focus: { n: number; key: number } }) {
  const groups = [
    { title: "Sources cited", items: evidence.filter((e) => e.cited) },
    { title: "Reviewed, not cited", items: evidence.filter((e) => !e.cited) },
  ].filter((g) => g.items.length);
  return (
    <>
      {groups.map((g) => (
        <section key={g.title} aria-label={g.title}>
          <h2 className="mb-2 text-sm font-semibold">{g.title} <span className="font-normal text-muted">{g.items.length}</span></h2>
          <Card><ul className="divide-y overflow-hidden rounded-xl">{g.items.map((e) => <Item key={e.id} item={e} active={focus.n === e.citation_number ? focus.key : 0} />)}</ul></Card>
        </section>
      ))}
    </>
  );
}
