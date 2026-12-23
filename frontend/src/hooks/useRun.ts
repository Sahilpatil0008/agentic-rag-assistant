import { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";
import type { RunDetail, TraceStep } from "../types";
import { isActive } from "../utils/format";

/** A run and its live trace. While it executes, steps and answer text arrive over Server-Sent Events. */
export function useRun(id: string | null) {
  const [run, setRun] = useState<RunDetail | null>(null);
  const [steps, setSteps] = useState<TraceStep[]>([]);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!id) return;
    let source: EventSource | null = null;
    let closed = false;
    setRun((r) => (r?.id === id ? r : null));
    setSteps([]); setDraft(""); setError("");

    const load = async () => {
      const detail = await api.run(id);
      if (closed) return;
      setRun(detail);
      setSteps(detail.trace);
      if (!isActive(detail.status)) return;
      source = new EventSource(`/api/research/${id}/stream`);
      source.onopen = () => { setDraft(""); setError(""); };  // the server replays the text so far on reconnect
      source.onerror = () => setError("Connection lost. Reconnecting. The research continues in the background.");
      source.onmessage = (message) => {
        const event = JSON.parse(message.data);
        if (event.type === "token") setDraft((d) => d + event.text);
        else if (event.type === "step") {
          if (event.node === "generator" && event.status === "running") setDraft("");
          setSteps((old) => [...old.filter((s) => s.step !== event.step), event].sort((a, b) => a.step - b.step));
          setRun((r) => r && { ...r, status: "running" });
        } else if (event.type === "done") {
          source?.close();
          api.run(id).then((d) => { if (!closed) { setRun(d); setSteps(d.trace); setDraft(""); } }, (e) => setError(e.message));
        }
      };
    };
    load().catch((e) => { if (!closed) setError(e.message); });
    return () => { closed = true; source?.close(); };
  }, [id, attempt]);

  return { run, steps, draft, error, reload: useCallback(() => setAttempt((a) => a + 1), []) };
}
