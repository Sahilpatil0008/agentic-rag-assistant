/**
 * Sends API requests. Normally that is `fetch`.
 *
 * Inside Streamlit this page is a component in a frame, and only the Streamlit script can reach the backend. Requests
 * are then posted to the script, which answers them in its next run. See deploy/streamlit/app.py.
 */
export const embedded = import.meta.env.MODE === "streamlit";

interface Pending { message: { id: string; method: string; path: string; body?: string; file?: { name: string; data: string } }; resolve: (r: Response) => void }
interface Reply { id: string; status: number; body: string; type: string }

const pending = new Map<string, Pending>();
let scheduled = false;

function visitor(): string {
  const known = localStorage.getItem("visitor");
  if (known) return known;
  const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
  localStorage.setItem("visitor", id);
  return id;
}

const post = (type: string, data: object = {}) => window.parent.postMessage({ isStreamlitMessage: true, type, ...data }, "*");

/** Streamlit keeps only the latest value, so each message carries every request that has no answer yet. */
function flush() {
  if (scheduled) return;
  scheduled = true;
  setTimeout(() => {
    scheduled = false;
    if (pending.size) post("streamlit:setComponentValue", { dataType: "json", value: { visitor: visitor(), requests: [...pending.values()].map((p) => p.message) } });
  }, 20);
}

if (embedded) {
  window.addEventListener("message", (event) => {
    if (event.source !== window.parent || event.data?.type !== "streamlit:render") return;
    for (const reply of (event.data.args?.replies ?? []) as Reply[]) {
      const waiting = pending.get(reply.id);
      if (!waiting) continue;
      pending.delete(reply.id);
      waiting.resolve(new Response(reply.status === 204 ? null : reply.body, { status: reply.status, headers: { "Content-Type": reply.type } }));
    }
  });
  post("streamlit:componentReady", { apiVersion: 1 });
  setInterval(flush, 5000);  // sends again if the script was restarted before it answered
}

async function base64(file: File): Promise<string> {
  const url = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as string);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
  return url.slice(url.indexOf(",") + 1);
}

export async function send(path: string, init: RequestInit = {}): Promise<Response> {
  if (!embedded) return fetch(path, init);
  const upload = init.body instanceof FormData ? (init.body.get("file") as File) : null;
  const message = {
    id: crypto.randomUUID(), method: init.method ?? "GET", path,
    ...(typeof init.body === "string" && { body: init.body }),
    ...(upload && { file: { name: upload.name, data: await base64(upload) } }),
  };
  return new Promise((resolve) => { pending.set(message.id, { message, resolve }); flush(); });
}

/** Save a file from the API. Works where a plain download link cannot reach the backend. */
export async function download(path: string, filename: string): Promise<void> {
  const response = await send(path);
  if (!response.ok) throw new Error("The report could not be downloaded.");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(await response.blob());
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
}
