import type { Comparison, Dataset, DocumentDetail, DocumentItem, EvaluationState, Overview, ResearchOptions, RunDetail, RunSummary, System, SystemInfo } from "../types";
import { send } from "./transport";

export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message); }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await send(`/api${path}`, init);
  } catch {
    throw new ApiError("Cannot reach the backend. Check that it is running.", 0);
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    const detail = body?.detail;
    const message = typeof detail === "string" ? detail : Array.isArray(detail) ? detail.map((d) => d.msg).join(". ") : null;
    throw new ApiError(message ?? (res.status >= 500 ? "The backend is not responding. Check that it is running." : res.statusText), res.status);
  }
  return res.status === 204 ? (undefined as T) : res.json();
}
const post = <T,>(path: string, body?: unknown) =>
  request<T>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) });

export const api = {
  startRun: (question: string, options: ResearchOptions, system: System = "agentic", session_id?: string) =>
    post<{ run_id: string; session_id: string }>("/research", { question, options, system, session_id }),
  runs: (q = "", offset = 0) => request<RunSummary[]>(`/research?limit=50&offset=${offset}&q=${encodeURIComponent(q)}`),
  run: (id: string) => request<RunDetail>(`/research/${id}`),
  cancelRun: (id: string) => post(`/research/${id}/cancel`),
  resumeRun: (id: string) => post(`/research/${id}/resume`),
  deleteRun: (id: string) => request<void>(`/research/${id}`, { method: "DELETE" }),
  documents: () => request<DocumentItem[]>("/documents"),
  document: (id: string) => request<DocumentDetail>(`/documents/${id}`),
  deleteDocument: (id: string) => request<void>(`/documents/${id}`, { method: "DELETE" }),
  loadSamples: () => post<DocumentItem[]>("/documents/samples"),
  upload: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<DocumentItem>("/documents/upload", { method: "POST", body: form });
  },
  datasets: () => request<Dataset[]>("/datasets"),
  preview: (table: string) => request<{ columns: string[]; rows: (string | number | null)[][] }>(`/datasets/${table}/preview`),
  system: () => request<SystemInfo>("/system"),
  overview: () => request<Overview>("/analytics/overview"),
  comparison: () => request<Comparison>("/analytics/comparison"),
  evaluation: () => request<EvaluationState>("/evaluate/results"),
  evaluate: (body: { system: System | "both"; category?: string; web?: boolean }) => post<{ total: number }>("/evaluate", body),
  stopEvaluation: () => post("/evaluate/stop"),
};

/** Download a model through the local Ollama server, reporting progress from 0 to 1 (null while size is unknown). */
export async function pullModel(model: string, onProgress: (status: string, fraction: number | null) => void): Promise<void> {
  const res = await fetch("/api/system/models/pull", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ model }),
  });
  if (!res.ok || !res.body) throw new ApiError("The download could not start.", res.status);
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += value;
    const events = buffer.split("\n\n");
    buffer = events.pop() ?? "";
    for (const e of events.filter((x) => x.startsWith("data: "))) {
      const data = JSON.parse(e.slice(6));
      if (data.type === "error") throw new ApiError(data.detail, 500);
      if (data.type === "progress") onProgress(data.status, data.total ? (data.completed ?? 0) / data.total : null);
    }
  }
}
