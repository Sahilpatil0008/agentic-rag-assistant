"""Cross-encoder reranking with a small trained ONNX model that runs in-process."""
import asyncio
import math
import threading

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class Reranker:
    """Loads in the background, because the first load downloads about 80 MB.

    Until it is ready, or if it cannot load, `score` returns None and callers use fused scores.
    """

    def __init__(self) -> None:
        self._model = None
        self._thread: threading.Thread | None = None
        self.status = "not loaded" if settings.reranker_enabled else "disabled"

    def start(self) -> None:
        """Begin loading without blocking. A daemon thread, so a stalled download never delays shutdown."""
        if self.status in ("not loaded", "unavailable"):
            self.status = "loading"
            self._thread = threading.Thread(target=self._load, name="reranker", daemon=True)
            self._thread.start()

    def wait(self, timeout: float | None = None) -> None:
        if self._thread:
            self._thread.join(timeout)

    def _load(self) -> None:
        try:
            from fastembed.rerank.cross_encoder import TextCrossEncoder
            cache_dir = settings.model_cache_dir or settings.data_dir / "models"
            self._model = TextCrossEncoder(settings.reranker_model, cache_dir=str(cache_dir))
            self.status = "ready"
        except Exception as exc:
            self.status = "unavailable"
            logger.warning("reranker unavailable, using fused scores", extra={"error": str(exc)[:200]})

    def _score(self, query: str, texts: list[str]) -> list[float]:
        return [1 / (1 + math.exp(-float(s))) for s in self._model.rerank(query, texts)]

    async def score(self, query: str, texts: list[str]) -> list[float] | None:
        """Relevance in [0, 1] for each text, or None when the model is not available."""
        if self._model is None:
            return None
        return await asyncio.to_thread(self._score, query, texts) if texts else []


reranker = Reranker()
