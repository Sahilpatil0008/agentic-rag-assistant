"""The two small models of the fast engine, run in this process with ONNX. No Ollama and no API key.

`LocalModels` offers the parts of the Ollama client that the rest of the app uses, so search and indexing do not need
to know which engine is running.
"""
import asyncio
import threading
from collections.abc import AsyncIterator
from dataclasses import dataclass

import numpy as np

from app.core.config import settings
from app.core.errors import ModelUnavailable
from app.core.logging import get_logger

logger = get_logger(__name__)
EMBEDDER = "nomic-ai/nomic-embed-text-v1.5-Q"
READER = "onnx-community/roberta-base-squad2-ONNX"  # trained to find an answer in a passage, or to say there is none
MAX_TOKENS, MAX_ANSWER_TOKENS = 384, 40


@dataclass
class Span:
    """The part of a text that answers a question. Below zero the reader thinks that the text has no answer."""
    start: int
    end: int
    score: float


class LocalModels:
    def __init__(self) -> None:
        self._embedder = self._reader = self._tokenizer = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()  # one job at a time: parallel jobs on two cores only slow each other
        self.error = ""

    def start(self) -> None:
        """Begin loading in the background. The first load downloads about 250 MB."""
        if self._thread is None:
            self._thread = threading.Thread(target=self._load, name="fast-models", daemon=True)
            self._thread.start()

    def wait(self, timeout: float | None = None) -> None:
        if self._thread:
            self._thread.join(timeout)

    def _load(self) -> None:
        try:
            import onnxruntime
            from fastembed import TextEmbedding
            from huggingface_hub import hf_hub_download
            from tokenizers import Tokenizer
            cache = str(settings.model_cache_dir or settings.data_dir / "models")
            options = onnxruntime.SessionOptions()
            options.intra_op_num_threads = settings.llm_num_thread or 0
            options.enable_cpu_mem_arena = False  # give memory back after each passage
            self._tokenizer = Tokenizer.from_file(hf_hub_download(READER, "tokenizer.json", cache_dir=cache))
            self._reader = onnxruntime.InferenceSession(
                hf_hub_download(READER, "onnx/model_quantized.onnx", cache_dir=cache), options,
                providers=["CPUExecutionProvider"])
            self._embedder = TextEmbedding(EMBEDDER, cache_dir=cache, threads=settings.llm_num_thread or None)
            self.error = ""
        except Exception as exc:
            logger.exception("fast models could not load")
            self.error = f"The models could not be loaded: {str(exc)[:200]}"

    @property
    def ready(self) -> bool:
        return self._embedder is not None

    async def ensure_ready(self, _model: str | None = None) -> None:
        if not self.ready:
            raise ModelUnavailable(self.error or "The models are still loading. Try again in a minute.")

    async def installed_models(self) -> list[dict]:
        if self.error:
            raise ModelUnavailable(self.error)
        return [{"name": n, "size": 0, "parameters": ""} for n in
                (settings.llm_model, settings.embedding_model)] if self.ready else []

    async def embed(self, texts: list[str], *, query: bool = False) -> np.ndarray:
        """Return L2-normalised embeddings, one row per text."""
        await self.ensure_ready()
        if not texts:
            return np.zeros((0, settings.embedding_dim), dtype=np.float32)
        prefix = "search_query: " if query else "search_document: "

        def run() -> np.ndarray:
            with self._lock:
                return np.asarray(list(self._embedder.embed([prefix + t for t in texts], batch_size=2)), np.float32)

        vectors = await asyncio.to_thread(run)
        return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)

    def _read(self, question: str, text: str) -> Span:
        self._tokenizer.enable_truncation(MAX_TOKENS, stride=96, strategy="only_second")
        first = self._tokenizer.encode(question[:400], text)
        best = Span(0, 0, -99.0)
        for part in (first, *first.overflowing):
            with self._lock:
                starts, ends = (x[0] for x in self._reader.run(None, {
                    "input_ids": np.array([part.ids], np.int64),
                    "attention_mask": np.array([part.attention_mask], np.int64)}))
            inside = np.array([s == 1 for s in part.sequence_ids])
            scores = np.where(inside, starts, -np.inf)[:, None] + np.where(inside, ends, -np.inf)[None, :]
            scores = np.where(np.triu(np.ones_like(scores)) - np.triu(np.ones_like(scores), MAX_ANSWER_TOKENS) > 0,
                              scores, -np.inf)
            i, j = np.unravel_index(int(np.argmax(scores)), scores.shape)
            score = float(scores[i, j] - starts[0] - ends[0])
            if score > best.score:
                best = Span(part.offsets[i][0], part.offsets[j][1], score)
        return best

    async def read(self, question: str, text: str) -> Span:
        """Find the answer to a question in a passage."""
        await self.ensure_ready()
        return await asyncio.to_thread(self._read, question, text)

    def word_rank(self, word: str) -> int | None:
        """How common a word is, 1 being the most common. None for words the reader has to spell out in pieces."""
        found = [self._tokenizer.token_to_id("\u0120" + w) for w in (word, word.lower())]
        return min((i for i in found if i is not None), default=None)

    async def close(self) -> None:
        return None

    async def chat(self, *_args, **_kwargs):
        raise ModelUnavailable("This server runs the fast engine, which has no writing model.")

    async def pull(self, _model: str) -> AsyncIterator[dict]:
        raise ModelUnavailable("The fast engine downloads its models by itself.")
        yield {}
