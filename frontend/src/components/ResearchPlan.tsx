import clsx from "clsx";
import { Check, CircleDashed, CornerDownRight, Database, FileText, Globe, Minus } from "lucide-react";
import type { RunDetail, Source, TraceStep } from "../types";
import { SOURCE_COLOR, SOURCE_LABEL, isActive, percent, plural } from "../utils/format";
import { Card, Meter } from "./ui";

const ICON: Record<Source, typeof Globe> = { documents: FileText, database: Database, web: Globe };
interface Line { question: string; source: Source; dependsOn: number[]; state: "waiting" | "working" | "answered" | "missing"; grade: number | null; retries: number; note: string }

/** Build the sub-question list from trace steps, so it is accurate while the run is still executing. */
export function planLines(run: RunDetail, steps: TraceStep[]): Line[] {
  if (run.tasks.length && !isActive(run.status)) {
    return run.tasks.map((t) => ({
      question: t.question, source: t.source, dependsOn: t.depends_on, retries: t.retry_count, grade: t.grade.evidence_score ?? null,
      state: t.status === "answered" ? "answered" : "missing",
      note: t.status === "answered" ? "" : t.status === "skipped" ? "Not researched" : t.grade.missing_information ? `Missing: ${t.grade.missing_information}` : "",
    }));
  }
  const planned = steps.findLast((s) => s.tasks)?.tasks ?? [];
  const lines: Line[] = planned.map((t) => ({ question: t.question, source: t.source, dependsOn: t.depends_on, state: "waiting", grade: null, retries: 0, note: "" }));
  for (const s of steps) {
    const line = s.task === null ? null : lines[s.task];
    if (!line) continue;
    if (s.source) line.source = s.source;
    line.retries = Math.max(line.retries, s.retry_count);
    if (s.node === "grader" && s.status !== "running") {
      line.grade = s.grade;
      line.state = s.status === "success" ? "answered" : "missing";
    } else line.state = "working";
    line.note = line.state === "working" ? s.action : "";
  }
  return lines;
}

export default function ResearchPlan({ run, steps }: { run: RunDetail; steps: TraceStep[] }) {
  const lines = planLines(run, steps);
  if (!lines.length) return null;
  return (
    <section aria-label="Research plan">
      <h2 className="mb-2 text-sm font-semibold">Research plan <span className="font-normal text-muted">{plural(lines.length, "question")}</span></h2>
      <Card>
        <ol className="divide-y">
          {lines.map((l, i) => {
            const Icon = ICON[l.source];
            const State = l.state === "answered" ? Check : l.state === "missing" ? Minus : CircleDashed;
            return (
              <li key={i} className="grid grid-cols-[1.25rem_1fr] gap-x-3 px-4 py-3 sm:grid-cols-[1.25rem_1fr_7rem]">
                <State size={18} aria-label={l.state} className={clsx("mt-0.5", l.state === "answered" ? "text-good" : l.state === "missing" ? "text-warn" : l.state === "working" ? "working text-accent" : "text-line-strong")} />
                <div className="min-w-0">
                  <p className={clsx("text-[0.9375rem]", l.state === "waiting" && "text-muted")}>{l.question}</p>
                  <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
                    <span className="flex items-center gap-1"><Icon size={12} style={{ color: SOURCE_COLOR[l.source] }} aria-hidden /> {SOURCE_LABEL[l.source]}</span>
                    {l.dependsOn.length > 0 && <span className="flex items-center gap-1"><CornerDownRight size={12} aria-hidden /> Uses answer {l.dependsOn.map((d) => d + 1).join(", ")}</span>}
                    {l.retries > 0 && <span className="font-medium text-warn">Retried {l.retries === 1 ? "once" : `${l.retries} times`}</span>}
                    {l.note && <span className="wrap-anywhere">{l.note}</span>}
                  </p>
                </div>
                {l.grade !== null && (
                  <div className="col-start-2 mt-2 flex items-center gap-2 sm:col-start-3 sm:mt-1 sm:self-start" title="Evidence grade">
                    <Meter value={l.grade} label="Evidence grade" color={l.state === "answered" ? "var(--good)" : "var(--warn)"} />
                    <span className="w-9 text-right text-xs text-muted tabular-nums">{percent(l.grade)}</span>
                  </div>
                )}
              </li>
            );
          })}
        </ol>
      </Card>
    </section>
  );
}
