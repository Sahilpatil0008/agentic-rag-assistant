"""Start-up and shutdown shared by the API server and the command-line tools."""
import asyncio
import sqlite3
from contextlib import asynccontextmanager

from alembic import command
from alembic.config import Config
from sqlalchemy import update

from app.core.config import BACKEND_DIR, settings
from app.core.logging import configure_logging, get_logger
from app.database.models import LOCAL_USER_ID, Document, EvaluationRun, User
from app.database.session import SessionLocal, engine
from app.retrieval.reranker import reranker
from app.services.llm import ollama
from app.services.runs import manager

logger = get_logger(__name__)


def _migrate() -> None:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    command.upgrade(config, "head")


@asynccontextmanager
async def running_app():
    configure_logging()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    sqlite3.connect(settings.datasets_path).close()  # the read-only connection needs the file to exist
    await asyncio.to_thread(_migrate)
    async with SessionLocal() as db:
        if await db.get(User, LOCAL_USER_ID) is None:
            db.add(User(id=LOCAL_USER_ID, name="Local user"))
        await db.execute(update(Document).where(Document.status.in_(("pending", "indexing"))).values(
            status="failed", stage="", error="The server stopped while indexing. Upload the file again."))
        await db.execute(update(EvaluationRun).where(EvaluationRun.status == "running").values(
            status="cancelled", error="The server stopped before it finished."))
        await db.commit()
    if settings.engine == "fast":
        ollama.start()
    reranker.start()
    await manager.start()
    logger.info("started", extra={"database": "postgresql" if settings.is_postgres else "sqlite"})
    try:
        yield
    finally:
        from app.evaluation import evaluator
        await evaluator.stop()
        await manager.stop()
        await ollama.close()
        await engine.dispose()
