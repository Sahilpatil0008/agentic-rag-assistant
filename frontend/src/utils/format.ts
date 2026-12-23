import type { RunStatus, Source } from "../types";

export const duration = (ms: number) =>
  ms < 1000 ? `${Math.round(ms)} ms` : ms < 60_000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.floor(ms / 60_000)} min ${Math.round((ms % 60_000) / 1000)} s`;
export const bytes = (n: number) =>
  n < 1024 ? `${n} B` : n < 1024 ** 2 ? `${Math.round(n / 1024)} KB` : n < 1024 ** 3 ? `${(n / 1024 ** 2).toFixed(1)} MB` : `${(n / 1024 ** 3).toFixed(1)} GB`;
export const percent = (n: number | null | undefined) => (n == null ? "–" : `${Math.round(n * 100)}%`);
export const number = (n: number) => n.toLocaleString();
export const when = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
export const plural = (n: number, word: string) => `${number(n)} ${word}${n === 1 ? "" : "s"}`;

export const isActive = (s?: RunStatus) => s === "queued" || s === "running";
export const STATUS: Record<RunStatus, { label: string; tone: "good" | "warn" | "bad" | "accent" | "plain" }> = {
  queued: { label: "Waiting", tone: "plain" }, running: { label: "Researching", tone: "accent" },
  completed: { label: "Answered", tone: "good" }, partial: { label: "Partly answered", tone: "warn" },
  insufficient: { label: "Not enough evidence", tone: "warn" }, failed: { label: "Failed", tone: "bad" },
  cancelled: { label: "Stopped", tone: "plain" }, interrupted: { label: "Interrupted", tone: "warn" },
};
export const SOURCE_LABEL: Record<Source | "document", string> = { documents: "Documents", document: "Document", database: "Database", web: "Web" };
export const SOURCE_COLOR: Record<string, string> = {
  documents: "var(--c1)", document: "var(--c1)", web: "var(--c2)", database: "var(--c3)",
};
