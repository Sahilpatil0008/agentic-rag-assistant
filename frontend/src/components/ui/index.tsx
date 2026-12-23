import clsx from "clsx";
import { AlertCircle, X } from "lucide-react";
import { useEffect, useRef, type ButtonHTMLAttributes, type HTMLAttributes, type InputHTMLAttributes, type ReactNode } from "react";

/** Small set of primitives in the shadcn/ui style: local source, styled with the design tokens in index.css. */

const VARIANTS = {
  primary: "bg-accent text-accent-ink hover:opacity-90",
  outline: "border border-line-strong bg-surface text-ink hover:bg-raised",
  ghost: "text-muted hover:bg-raised hover:text-ink",
  danger: "border border-line-strong bg-surface text-bad hover:bg-bad-soft",
};
export function Button({ variant = "outline", size = "md", className, ...props }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: keyof typeof VARIANTS; size?: "sm" | "md" | "icon" }) {
  return (
    <button type="button" {...props} className={clsx(
      "inline-flex shrink-0 items-center justify-center gap-2 rounded-lg font-medium whitespace-nowrap transition disabled:cursor-not-allowed disabled:opacity-45",
      size === "sm" ? "h-8 px-3 text-[0.8125rem]" : size === "icon" ? "size-9" : "h-10 px-4 text-sm", VARIANTS[variant], className)} />
  );
}

export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div {...props} className={clsx("rounded-xl border border-line bg-surface", className)} />;
}

const TONES = {
  plain: "bg-raised text-muted", accent: "bg-accent-soft text-accent", good: "bg-good-soft text-good",
  warn: "bg-warn-soft text-warn", bad: "bg-bad-soft text-bad",
};
export function Badge({ tone = "plain", children, className }: { tone?: keyof typeof TONES; children: ReactNode; className?: string }) {
  return <span className={clsx("inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-xs font-medium whitespace-nowrap", TONES[tone], className)}>{children}</span>;
}

export function Input({ className, ...props }: InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={clsx("h-10 w-full rounded-lg border border-line-strong bg-surface px-3 text-sm placeholder:text-muted", className)} />;
}

export function Notice({ tone = "bad", children, action }: { tone?: "bad" | "warn" | "accent"; children: ReactNode; action?: ReactNode }) {
  return (
    <div role={tone === "bad" ? "alert" : "status"} className={clsx("flex flex-wrap items-center gap-3 rounded-lg px-4 py-3 text-sm", TONES[tone])}>
      <AlertCircle size={16} className="shrink-0" aria-hidden />
      <div className="min-w-0 flex-1 wrap-anywhere">{children}</div>
      {action}
    </div>
  );
}

export function Meter({ value, label, color = "var(--accent)" }: { value: number; label: string; color?: string }) {
  return (
    <div role="meter" aria-valuemin={0} aria-valuemax={1} aria-valuenow={value} aria-label={label} className="h-1.5 w-full overflow-hidden rounded-full bg-line">
      <div className="h-full rounded-full transition-[width] duration-500" style={{ width: `${Math.round(value * 100)}%`, background: color }} />
    </div>
  );
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 px-6 py-14 text-center">
      <p className="font-medium">{title}</p>
      {children && <p className="max-w-md text-sm text-muted">{children}</p>}
      {action && <div className="mt-3">{action}</div>}
    </div>
  );
}

/** Modal built on the native <dialog>, which handles focus trapping and Escape. */
export function Dialog({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  return (
    <dialog ref={ref} onClose={onClose} onClick={(e) => e.target === ref.current && ref.current?.close()} aria-label={title}
      className={clsx("m-auto max-h-[85vh] w-[calc(100%-2rem)] overflow-hidden rounded-xl border border-line bg-surface p-0 text-ink backdrop:bg-black/45", wide ? "max-w-4xl" : "max-w-md")}>
      <div className="flex max-h-[85vh] flex-col">
        <div className="flex items-center justify-between gap-4 border-b py-3 pr-3 pl-5">
          <h2 className="truncate font-semibold">{title}</h2>
          <Button variant="ghost" size="icon" aria-label="Close" onClick={() => ref.current?.close()}><X size={16} /></Button>
        </div>
        <div className="overflow-y-auto p-5">{children}</div>
      </div>
    </dialog>
  );
}

export function PageHeader({ title, children, actions }: { title: string; children?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {children && <p className="mt-1 max-w-2xl text-sm text-muted">{children}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </header>
  );
}

export function DataTable({ columns, rows }: { columns: string[]; rows: (string | number | null)[][] }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-line">
      <table className="data-table">
        <thead><tr>{columns.map((c) => <th key={c} scope="col">{c}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j}>{v ?? "–"}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}
