/**
 * API client. All calls use relative /api paths (proxied by Vite in dev),
 * so the browser never references localhost directly.
 */
import type {
  AnalyticsOverview,
  Comparison,
  DocumentItem,
  EvalResult,
  HealthResponse,
  ResearchResponse,
  RunDetail,
  RunListItem,
  StreamDoneEvent,
  TraceStep,
} from "../types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, init);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail || JSON.stringify(body);
    } catch {
      /* keep statusText */
    }
    throw new Error(`${res.status}: ${detail}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => request<HealthResponse>("/api/health"),

  listRuns: () => request<RunListItem[]>("/api/research"),
  getRun: (id: string) => request<RunDetail>(`/api/research/${id}`),
  getTrace: (id: string) =>
    request<{ trace: TraceStep[]; plan: unknown }>(`/api/research/${id}/trace`),

  listDocuments: () => request<DocumentItem[]>("/api/documents"),
  deleteDocument: (id: string) =>
    request<{ deleted: string }>(`/api/documents/${id}`, { method: "DELETE" }),

  uploadDocument: async (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<DocumentItem>("/api/documents/upload", { method: "POST", body: form });
  },

  evaluate: (system: string) =>
    request<{ evaluated: number }>("/api/evaluate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ system }),
    }),
  evalResults: () => request<EvalResult[]>("/api/evaluate/results"),
  analyticsOverview: () => request<AnalyticsOverview>("/api/analytics/overview"),
  analyticsComparison: () => request<Comparison>("/api/analytics/comparison"),
};

export interface StreamHandlers {
  onStep: (step: TraceStep) => void;
  onDone: (ev: StreamDoneEvent) => void;
  onError: (msg: string) => void;
}

/**
 * Run research over POST /api/research/stream and dispatch real SSE events
 * as the backend graph executes (live trace, no polling).
 */
export async function streamResearch(
  body: { question: string; sources: string[]; session_id?: string },
  handlers: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  let res: Response;
  try {
    res = await fetch("/api/research/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
  } catch (e) {
    handlers.onError(e instanceof Error ? e.message : String(e));
    return;
  }
  if (!res.ok || !res.body) {
    handlers.onError(`Request failed: ${res.status} ${res.statusText}`);
    return;
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const chunks = buffer.split("\n\n");
      buffer = chunks.pop() || "";
      for (const chunk of chunks) {
        const line = chunk.trim();
        if (!line.startsWith("data: ")) continue;
        const payload = JSON.parse(line.slice(6));
        if (payload.type === "done") {
          handlers.onDone(payload as StreamDoneEvent);
        } else if (payload.type === "error") {
          handlers.onError(payload.detail || "Stream error");
        } else {
          handlers.onStep(payload as TraceStep);
        }
      }
    }
  } catch (e) {
    if ((e as Error).name !== "AbortError") {
      handlers.onError(e instanceof Error ? e.message : String(e));
    }
  }
}

/** Synchronous research call (used by evaluate and non-streaming paths). */
export function runResearch(question: string, sources: string[]): Promise<ResearchResponse> {
  return request<ResearchResponse>("/api/research", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, sources }),
  });
}
