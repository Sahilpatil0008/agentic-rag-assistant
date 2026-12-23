"""Runs the evaluation set through both systems and stores one scored row per question and system."""
import asyncio
import json

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.errors import AppError
from app.core.logging import get_logger
from app.database.models import Document, EvaluationResult, EvaluationRun, ResearchRun, TraceStep
from app.database.session import SessionLocal
from app.evaluation import metrics
from app.retrieval.reranker import reranker
from app.services.run_context import Limits
from app.services.runs import manager

logger = get_logger(__name__)
_active: dict[str, asyncio.Task] = {}


def load_questions() -> list[dict]:
    return json.loads((settings.evaluation_dir / "datasets" / "eval_questions.json").read_text(encoding="utf-8"))


async def start(system: str = "both", category: str | None = None, question_ids: list[str] | None = None,
                limit: int | None = None, web: bool = False) -> EvaluationRun:
    if any(not t.done() for t in _active.values()):
        raise AppError("An evaluation is already running.")
    questions = [q for q in load_questions() if (not category or q["category"] == category)
                 and (not question_ids or q["id"] in question_ids)][:limit]
    async with SessionLocal() as db:
        indexed = set(await db.scalars(select(Document.filename).where(Document.status == "indexed")))
    missing = {s for q in questions for s in q["sources"] if s != "web"} - indexed
    if missing:
        raise AppError(f"Load the sample data first. Missing: {', '.join(sorted(missing))}.")
    skipped = [q["id"] for q in questions if "web" in q["sources"] and not web]
    questions = [q for q in questions if q["id"] not in skipped]
    if not questions:
        raise AppError("No questions to run. Cross-source questions need web search enabled.")
    systems = ["agentic", "baseline"] if system == "both" else [system]
    await asyncio.to_thread(reranker.wait, 120)  # every question must run with the same retrieval setup
    config = {"reranker": reranker.status, "systems": systems, "category": category, "web": web,
              "model": settings.llm_model, "embedding_model": settings.embedding_model, "limits": Limits().model_dump()}
    async with SessionLocal() as db:
        ev = EvaluationRun(config=config, total=len(questions) * len(systems), skipped=skipped)
        db.add(ev)
        await db.commit()
    _active[ev.id] = asyncio.create_task(_run(ev.id, questions, systems, web))
    return ev


async def wait(evaluation_id: str) -> None:
    await _active[evaluation_id]


async def stop() -> None:
    for t in _active.values():
        t.cancel()
    await asyncio.gather(*_active.values(), return_exceptions=True)
    _active.clear()


async def _finish(evaluation_id: str, status: str, error: str = "") -> None:
    async with SessionLocal() as db:
        ev = await db.get(EvaluationRun, evaluation_id)
        ev.status, ev.error = status, error
        await db.commit()


async def _run(evaluation_id: str, questions: list[dict], systems: list[str], web: bool) -> None:
    try:
        for question in questions:
            for system in systems:
                await _evaluate_one(evaluation_id, question, system, web)
        await _finish(evaluation_id, "completed")
    except asyncio.CancelledError:
        await _finish(evaluation_id, "cancelled", "Stopped before it finished.")
    except Exception as exc:
        logger.exception("evaluation failed", extra={"evaluation_id": evaluation_id})
        await _finish(evaluation_id, "failed", str(exc)[:500])


async def _evaluate_one(evaluation_id: str, question: dict, system: str, web: bool) -> None:
    sources = ["documents"] if system == "baseline" else ["documents", "database"]
    if system == "agentic" and web and "web" in question["sources"]:
        sources.append("web")  # only where needed: the web would make the unanswerable questions answerable
    run = await manager.create(question["question"], system, {"sources": sources}, is_evaluation=True)
    await manager.launch(run.id)
    async with SessionLocal() as db:
        run = await db.scalar(select(ResearchRun).where(ResearchRun.id == run.id).options(
            selectinload(ResearchRun.evidence), selectinload(ResearchRun.usage)))
        if run.status in ("failed", "cancelled", "interrupted"):
            raise AppError(f"{question['id']} ({system}) {run.status}: {run.error}")
        steps = await db.scalar(select(func.count()).select_from(TraceStep).where(TraceStep.run_id == run.id))
        items = [{"source_type": e.source_type, "source_name": e.source_name, "meta": e.meta, "cited": e.cited}
                 for e in run.evidence if e.meta.get("used", True)]
        declined = metrics.abstained(run.answer, run.status)
        db.add(EvaluationResult(
            evaluation_id=evaluation_id, run_id=run.id, question_id=question["id"], question=question["question"],
            category=question["category"], system=system, status=run.status, answer=run.answer,
            accuracy=metrics.accuracy(question, run.answer, run.status),
            citation_precision=None if declined else metrics.citation_precision(question,
                                                                                [i for i in items if i["cited"]]),
            citation_coverage=None if declined else metrics.citation_coverage(run.answer, len(items)),
            retrieval_relevance=metrics.retrieval_relevance(question, items),
            steps=steps, latency_ms=run.duration_ms, tokens=run.usage.input_tokens + run.usage.output_tokens,
            cost_usd=run.usage.cost_usd, tool_calls=run.tool_calls, retries=run.retries))
        ev = await db.get(EvaluationRun, evaluation_id)
        ev.completed += 1
        await db.commit()
