"""Client for the locally running Ollama server: chat, structured output, embeddings, model management."""
import asyncio
import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass

import httpx
import numpy as np

from app.core.config import settings
from app.core.errors import ModelUnavailable
from app.core.logging import get_logger

logger = get_logger(__name__)
TokenCallback = Callable[[str], Awaitable[None]]


@dataclass
class ChatResult:
    text: str
    input_tokens: int
    output_tokens: int
    duration_ms: int
    truncated: bool


def _same_model(wanted: str, installed: str) -> bool:
    return installed == wanted or installed == f"{wanted}:latest"


class OllamaClient:
    """Thin async wrapper. Generation is serialised: parallel calls on one CPU/GPU only slow each other."""

    def __init__(self, base_url: str | None = None, transport: httpx.AsyncBaseTransport | None = None):
        self._base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self._transport = transport
        self._http: httpx.AsyncClient | None = None
        self._lock = asyncio.Lock()

    @property
    def http(self) -> httpx.AsyncClient:
        if self._http is None:
            timeout = httpx.Timeout(settings.llm_call_timeout_s, connect=5)
            self._http = httpx.AsyncClient(base_url=self._base_url, timeout=timeout, transport=self._transport,
                                           trust_env=False)
        return self._http

    async def close(self) -> None:
        if self._http:
            await self._http.aclose()
            self._http = None

    async def _raise_for(self, res: httpx.Response, model: str) -> None:
        if res.status_code == 404:
            raise ModelUnavailable(f"Model '{model}' is not installed. Run: ollama pull {model}")
        if res.is_error:
            body = (await res.aread()).decode(errors="replace")[:300]
            raise ModelUnavailable(f"Ollama returned {res.status_code}: {body}")

    def _unreachable(self, exc: Exception) -> ModelUnavailable:
        return ModelUnavailable(f"Cannot use Ollama at {self._base_url} ({type(exc).__name__}). "
                                "Install it from https://ollama.com and make sure it is running.")

    async def chat(self, messages: list[dict], *, model: str | None = None, schema: dict | None = None,
                   max_tokens: int = 512, on_token: TokenCallback | None = None) -> ChatResult:
        """Run one completion. `schema` constrains decoding to valid JSON for that schema."""
        model = model or settings.llm_model
        options: dict = {"temperature": 0, "seed": 7, "num_ctx": settings.llm_num_ctx, "num_predict": max_tokens}
        if settings.llm_num_thread:
            options["num_thread"] = settings.llm_num_thread
        body = {"model": model, "messages": messages, "stream": True, "think": False,
                "keep_alive": "30m", "options": options}
        if schema:
            body["format"] = schema
        parts: list[str] = []
        final: dict = {}
        async with self._lock:
            started = time.perf_counter()
            try:
                async with self.http.stream("POST", "/api/chat", json=body) as res:
                    await self._raise_for(res, model)
                    async for line in res.aiter_lines():
                        if not line:
                            continue
                        event = json.loads(line)
                        if event.get("error"):
                            raise ModelUnavailable(f"Ollama: {event['error']}")
                        token = event.get("message", {}).get("content", "")
                        if token:
                            parts.append(token)
                            if on_token:
                                await on_token(token)
                            if schema and len(parts) > 24 and not "".join(parts[-24:]).strip():
                                final = {"done_reason": "length", "eval_count": len(parts)}
                                break  # constrained decoding stuck on whitespace, let the caller retry
                        if event.get("done"):
                            final = event
            except httpx.HTTPError as exc:
                raise self._unreachable(exc) from exc
        return ChatResult("".join(parts), final.get("prompt_eval_count", 0), final.get("eval_count", 0),
                          int((time.perf_counter() - started) * 1000), final.get("done_reason") == "length")

    async def embed(self, texts: list[str], *, query: bool = False) -> np.ndarray:
        """Return L2-normalised embeddings, one row per text."""
        if not texts:
            return np.zeros((0, settings.embedding_dim), dtype=np.float32)
        model = settings.embedding_model
        prefix = ("search_query: " if query else "search_document: ") if "nomic" in model else ""
        rows: list[list[float]] = []
        try:
            for start in range(0, len(texts), 32):
                batch = [prefix + t for t in texts[start:start + 32]]
                res = await self.http.post("/api/embed", json={"model": model, "input": batch,
                                                               "truncate": True, "keep_alive": "30m"})
                await self._raise_for(res, model)
                rows += res.json()["embeddings"]
        except httpx.HTTPError as exc:
            raise self._unreachable(exc) from exc
        vecs = np.asarray(rows, dtype=np.float32)
        if vecs.shape[1] != settings.embedding_dim:
            raise ModelUnavailable(f"'{model}' returns {vecs.shape[1]}-dimensional vectors but EMBEDDING_DIM is "
                                   f"{settings.embedding_dim}.")
        return vecs / np.maximum(np.linalg.norm(vecs, axis=1, keepdims=True), 1e-9)

    async def installed_models(self) -> list[dict]:
        try:
            res = await self.http.get("/api/tags", timeout=5)
            res.raise_for_status()
        except httpx.HTTPError as exc:
            raise self._unreachable(exc) from exc
        return [{"name": m["name"], "size": m.get("size", 0),
                 "parameters": m.get("details", {}).get("parameter_size", "")} for m in res.json()["models"]]

    async def ensure_ready(self, model: str | None = None) -> None:
        """Raise ModelUnavailable, with the exact fix, unless every required model is installed."""
        names = [m["name"] for m in await self.installed_models()]
        missing = [w for w in (model or settings.llm_model, settings.embedding_model)
                   if not any(_same_model(w, n) for n in names)]
        if missing:
            raise ModelUnavailable("Missing local model(s). Run: " +
                                   " && ".join(f"ollama pull {m}" for m in missing))

    async def pull(self, model: str) -> AsyncIterator[dict]:
        """Download a model, yielding Ollama's progress events."""
        try:
            async with self.http.stream("POST", "/api/pull", json={"model": model},
                                        timeout=httpx.Timeout(None, connect=5)) as res:
                await self._raise_for(res, model)
                async for line in res.aiter_lines():
                    if line:
                        yield json.loads(line)
        except httpx.HTTPError as exc:
            raise self._unreachable(exc) from exc


def _client():
    if settings.engine == "fast":
        from app.fast.models import LocalModels
        return LocalModels()
    return OllamaClient()


ollama = _client()
