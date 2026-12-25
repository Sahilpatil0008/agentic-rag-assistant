import { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";
import { embedded } from "../services/transport";
import type { RunDetail, TraceStep } from "../types";
import { isActive } from "../utils/format";

/** Without a live event for this long, ask the server instead. Some tunnels and proxies hold events back. */
const QUIET_MS = embedded ? 0 : 5000;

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
    let timer = 0;
    let closed = false;
    setRun((r) => (r?.id === id ? r : null));
    setSteps([]); setDraft(""); setError("");

    const load = async () => {
      const detail = await api.run(id);
      if (closed) return;
      setRun(detail);
      setSteps(detail.trace);
      if (!isActive(detail.status)) return;
      let heard = Date.now();
      const stop = () => { source?.close(); window.clearInterval(timer); };
      timer = window.setInterval(async () => {
        if (Date.now() - heard < QUIET_MS) return;
        const now = await api.run(id).catch(() => null);
        if (closed || !now) return;
        setError("");
        setRun(now);
        setSteps(now.trace);
        if (!isActive(now.status)) { stop(); setDraft(""); }
      }, embedded ? 700 : 3000);
      if (embedded) return;  // live events cannot reach a frame inside Streamlit
      source = new EventSource(`/api/research/${id}/stream`);
      source.onopen = () => { setDraft(""); setError(""); };  // the server replays the text so far on reconnect
      source.onerror = () => setError("Connection lost. Reconnecting. The research continues in the background.");
      source.onmessage = (message) => {
        heard = Date.now();
        const event = JSON.parse(message.data);
        if (event.type === "token") setDraft((d) => d + event.text);
        else if (event.type === "step") {
          if (event.node === "generator" && event.status === "running") setDraft("");
          setSteps((old) => [...old.filter((s) => s.step !== event.step), event].sort((a, b) => a.step - b.step));
          setRun((r) => r && { ...r, status: "running" });
        } else if (event.type === "done") {
          stop();
          api.run(id).then((d) => { if (!closed) { setRun(d); setSteps(d.trace); setDraft(""); } }, (e) => setError(e.message));
        }
      };
    };
    load().catch((e) => { if (!closed) setError(e.message); });
    return () => { closed = true; source?.close(); window.clearInterval(timer); };
  }, [id, attempt]);

  return { run, steps, draft, error, reload: useCallback(() => setAttempt((a) => a + 1), []) };
}
