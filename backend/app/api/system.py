"""Health, model status and model downloads."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.research import sse
from app.core.config import settings
from app.core.errors import AppError, ModelUnavailable
from app.database.session import get_db
from app.retrieval.reranker import reranker
from app.schemas.schemas import PullRequest
from app.services.llm import _same_model, ollama
from app.services.run_context import Limits

router = APIRouter(prefix="/api", tags=["system"])


async def _models() -> dict:
    required = [{"name": settings.llm_model, "role": "Finding the answer in a passage" if settings.engine == "fast"
                 else "Planning, SQL, grading, writing, verification"},
                {"name": settings.embedding_model, "role": "Embeddings"}]
    try:
        installed = await ollama.installed_models()
        error = ""
    except ModelUnavailable as exc:
        installed, error = [], str(exc)
    for r in required:
        r["installed"] = any(_same_model(r["name"], m["name"]) for m in installed)
    return {"reachable": not error, "error": error, "installed": installed, "required": required,
            "ready": not error and all(r["installed"] for r in required)}


@router.get("/health")
async def health(db: AsyncSession = Depends(get_db)) -> dict:
    """Liveness plus dependency status. `degraded` means the API works but the local models are not ready."""
    await db.execute(text("SELECT 1"))
    models = await _models()
    return {"status": "ok" if models["ready"] else "degraded", "models_ready": models["ready"],
            "model": settings.llm_model, "detail": models["error"]}


@router.get("/system")
async def system() -> dict:
    return {"engine": settings.engine, "models": await _models(),
            "reranker": {"name": settings.reranker_model, "status": reranker.status},
            "database": "PostgreSQL + pgvector" if settings.is_postgres else "SQLite",
            "web_search": ("SearXNG, " if settings.searxng_url else "") + "DuckDuckGo, Wikipedia, Bing"
            + (", Google News" if settings.engine == "fast" else ""),
            "limits": Limits().model_dump(), "evidence_threshold": settings.evidence_threshold,
            "chunk_size": settings.chunk_size, "chunk_overlap": settings.chunk_overlap,
            "max_document_mb": settings.max_document_mb}


@router.post("/system/models/pull")
async def pull_model(req: PullRequest):
    """Download a model through the local Ollama server, streaming progress."""
    if settings.share_password:
        raise HTTPException(403, "Model downloads are off while the app is shared.")
    async def events():
        try:
            async for p in ollama.pull(req.model):
                if p.get("error"):
                    raise AppError(p["error"])
                yield {"type": "progress", "status": p.get("status", ""), "completed": p.get("completed"),
                       "total": p.get("total")}
            yield {"type": "done"}
        except AppError as exc:
            yield {"type": "error", "detail": str(exc)}
    return sse(events())
