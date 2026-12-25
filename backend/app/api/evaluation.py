"""Evaluation jobs and analytics. Every number comes from stored runs."""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import TypeAdapter
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.database.models import EvaluationResult, EvaluationRun, Evidence, ResearchRun, UsageMetrics
from app.database.session import get_db
from app.evaluation import evaluator
from app.evaluation.report import FIELDS, summarise
from app.schemas.schemas import EvaluateRequest, UtcDatetime
from app.services.llm import ollama

_utc = TypeAdapter(UtcDatetime).validate_python
router = APIRouter(prefix="/api", tags=["evaluation and analytics"])


async def _latest(db: AsyncSession) -> EvaluationRun | None:
    """The most recent evaluation that has at least one result."""
    return await db.scalar(select(EvaluationRun).where(EvaluationRun.completed > 0)
                           .order_by(EvaluationRun.created_at.desc()).limit(1))


@router.post("/evaluate", status_code=202)
async def evaluate(req: EvaluateRequest) -> dict:
    """Start an evaluation in the background. Poll `/api/evaluate/results` for progress."""
    if settings.engine == "fast" and req.system != "agentic":
        raise HTTPException(409, "The comparison needs the full engine.")
    await ollama.ensure_ready()
    ev = await evaluator.start(req.system, req.category, req.question_ids, req.limit, req.web)
    return {"evaluation_id": ev.id, "total": ev.total, "skipped": ev.skipped}


@router.post("/evaluate/stop", status_code=202)
async def stop_evaluation() -> dict:
    await evaluator.stop()
    return {"status": "stopped"}


@router.get("/evaluate/results")
async def results(db: AsyncSession = Depends(get_db)) -> dict:
    newest = await db.scalar(select(EvaluationRun).order_by(EvaluationRun.created_at.desc()).limit(1))
    if newest is None:
        return {"evaluation": None, "results": []}
    rows = await db.scalars(select(EvaluationResult).where(EvaluationResult.evaluation_id == newest.id)
                            .order_by(EvaluationResult.id))
    return {"evaluation": {"id": newest.id, "status": newest.status, "total": newest.total, "error": newest.error,
                           "completed": newest.completed, "skipped": newest.skipped, "config": newest.config,
                           "created_at": _utc(newest.created_at)},
            "results": [{"question_id": r.question_id, "question": r.question, "category": r.category,
                         "system": r.system, "status": r.status, "run_id": r.run_id,
                         **{f: getattr(r, f) for f in FIELDS}} for r in rows]}


@router.get("/analytics/comparison")
async def comparison(db: AsyncSession = Depends(get_db)) -> dict:
    ev = await _latest(db)
    if ev is None:
        return {"evaluation_id": None, "systems": {}}
    rows = list(await db.scalars(select(EvaluationResult).where(EvaluationResult.evaluation_id == ev.id)))
    return {"evaluation_id": ev.id, "created_at": _utc(ev.created_at), "status": ev.status, "config": ev.config,
            "skipped": ev.skipped, "systems": summarise(rows)}


@router.get("/analytics/overview")
async def overview(db: AsyncSession = Depends(get_db),
                   ids: list[str] | None = Query(None, description="Only these runs.")) -> dict:
    mine = (ResearchRun.is_evaluation.is_(False), ResearchRun.system == "agentic",
            *([ResearchRun.id.in_(ids)] if ids is not None else []))
    finished = ResearchRun.status.in_(("completed", "partial", "insufficient"))
    total, ok, latency, tools, retries = (await db.execute(select(
        func.count(ResearchRun.id),
        func.sum(case((ResearchRun.status.in_(("completed", "partial")), 1), else_=0)),
        func.avg(case((finished, ResearchRun.duration_ms))),
        func.avg(case((finished, ResearchRun.tool_calls))),
        func.avg(case((finished, ResearchRun.retries)))).where(*mine))).one()
    tokens, cost, calls = (await db.execute(select(
        func.sum(UsageMetrics.input_tokens + UsageMetrics.output_tokens), func.sum(UsageMetrics.cost_usd),
        func.sum(UsageMetrics.llm_calls)).join(ResearchRun, ResearchRun.id == UsageMetrics.run_id)
        .where(*mine))).one()

    async def grouped(column, *joins) -> dict:
        query = select(column, func.count()).select_from(ResearchRun)
        for target, condition in joins:
            query = query.join(target, condition)
        return {str(k): n for k, n in (await db.execute(query.where(*mine).group_by(column))).all()}

    recent = await db.scalars(select(ResearchRun).where(*mine, finished)
                              .order_by(ResearchRun.created_at.desc()).limit(30))
    return {"total_requests": total, "successful": int(ok or 0), "avg_latency_ms": round(float(latency or 0)),
            "avg_tool_calls": round(float(tools or 0), 2), "avg_retries": round(float(retries or 0), 2),
            "total_tokens": int(tokens or 0), "estimated_cost_usd": round(float(cost or 0), 6),
            "llm_calls": int(calls or 0), "status_distribution": await grouped(ResearchRun.status),
            "source_distribution": await grouped(Evidence.source_type, (Evidence, Evidence.run_id == ResearchRun.id)),
            "retry_distribution": await grouped(ResearchRun.retries),
            "history": [{"run_id": r.id, "question": r.question, "created_at": _utc(r.created_at), "status": r.status,
                         "duration_ms": r.duration_ms, "tool_calls": r.tool_calls, "retries": r.retries}
                        for r in reversed(list(recent))]}
