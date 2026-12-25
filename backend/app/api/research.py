"""Research runs: start, inspect, stream, stop, resume, export, delete."""
import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse, StreamingResponse
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.ratelimit import rate_limit
from app.database.models import ResearchRun, ResearchSession, TraceStep
from app.database.session import get_db
from app.schemas.schemas import ResearchRequest, RunCreated, RunDetail, RunSummary, SessionRun
from app.services.llm import ollama
from app.services.runs import ACTIVE, RESUMABLE, build_catalog, manager

router = APIRouter(prefix="/api/research", tags=["research"])


def sse(events: AsyncIterator[dict]) -> StreamingResponse:
    async def body():
        async for event in events:
            yield ": ping\n\n" if event["type"] == "ping" else f"data: {json.dumps(event, default=str)}\n\n"
    return StreamingResponse(body(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


async def _get(db: AsyncSession, run_id: str, full: bool = False) -> ResearchRun:
    query = select(ResearchRun).where(ResearchRun.id == run_id)
    if full:
        query = query.options(selectinload(ResearchRun.tasks), selectinload(ResearchRun.evidence),
                              selectinload(ResearchRun.usage))
    run = await db.scalar(query)
    if run is None:
        raise HTTPException(404, "Research run not found.")
    return run


async def _trace(db: AsyncSession, run_id: str) -> list[dict]:
    return list(await db.scalars(select(TraceStep.payload).where(TraceStep.run_id == run_id)
                                 .order_by(TraceStep.step)))


@router.post("", response_model=RunCreated, status_code=202,
             dependencies=[Depends(rate_limit("research", settings.rate_limit_research))])
async def start_research(req: ResearchRequest):
    """Start a run in the background. Follow it at `/api/research/{run_id}/stream`."""
    await ollama.ensure_ready(req.options.model)
    if settings.engine == "fast" and req.system == "baseline":
        raise HTTPException(409, "The comparison needs the full engine.")
    options = req.options.model_dump()
    if req.system == "baseline":
        options["sources"] = ["documents"]
    if not await build_catalog(options):
        raise HTTPException(409, "The selected sources are empty. Upload a document or turn on web search.")
    run = await manager.create(req.question, req.system, options, req.session_id)
    manager.launch(run.id)
    return RunCreated(run_id=run.id, session_id=run.session_id, status=run.status)


@router.get("", response_model=list[RunSummary])
async def list_runs(db: AsyncSession = Depends(get_db), q: str = Query("", max_length=200),
                    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                    ids: list[str] | None = Query(None, description="Only these runs.")):
    query = select(ResearchRun).where(ResearchRun.is_evaluation.is_(False))
    if ids is not None:
        query = query.where(ResearchRun.id.in_(ids))
    if q.strip():
        query = query.where(ResearchRun.question.icontains(q.strip(), autoescape=True))
    return list(await db.scalars(query.order_by(ResearchRun.created_at.desc()).limit(limit).offset(offset)))


@router.get("/{run_id}", response_model=RunDetail)
async def get_run(run_id: str, db: AsyncSession = Depends(get_db)):
    run = await _get(db, run_id, full=True)
    siblings = await db.scalars(select(ResearchRun).where(ResearchRun.session_id == run.session_id)
                                .order_by(ResearchRun.created_at))
    out = RunDetail.model_validate(run)
    live = manager.live.get(run_id)
    out.trace = await _trace(db, run_id)
    if live and live.current and live.current["step"] > max((t["step"] for t in out.trace), default=0):
        out.trace.append(live.current)
    out.session_runs = [SessionRun(id=s.id, question=s.question, status=s.status) for s in siblings]
    return out


@router.get("/{run_id}/trace")
async def get_trace(run_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    run = await _get(db, run_id)
    return {"run_id": run_id, "status": run.status, "plan": run.plan, "trace": await _trace(db, run_id)}


@router.get("/{run_id}/stream")
async def stream_run(run_id: str, db: AsyncSession = Depends(get_db)):
    """Server-Sent Events: `step`, `token`, then `done`. Reconnecting replays earlier steps first."""
    await _get(db, run_id)
    return sse(manager.stream(run_id))


@router.post("/{run_id}/cancel", status_code=202)
async def cancel_run(run_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    await _get(db, run_id)
    if not await manager.cancel(run_id):
        raise HTTPException(409, "This run is not in progress.")
    return {"run_id": run_id, "status": "cancelled"}


@router.post("/{run_id}/resume", response_model=RunCreated, status_code=202)
async def resume_run(run_id: str, db: AsyncSession = Depends(get_db)):
    """Continue an interrupted, cancelled or failed run from its last completed step."""
    run = await _get(db, run_id)
    if run.status not in RESUMABLE or run_id in manager.live:
        raise HTTPException(409, "Only an interrupted, cancelled or failed run can be resumed.")
    await ollama.ensure_ready(run.model)
    await manager.resume(run_id)
    return RunCreated(run_id=run_id, session_id=run.session_id, status="queued")


@router.delete("/{run_id}", status_code=204)
async def delete_run(run_id: str, db: AsyncSession = Depends(get_db)):
    run = await _get(db, run_id)
    if run.status in ACTIVE and run_id in manager.live:
        raise HTTPException(409, "Stop this run before deleting it.")
    session_id = run.session_id
    await db.delete(run)
    await db.flush()
    if await db.scalar(select(ResearchRun.id).where(ResearchRun.session_id == session_id).limit(1)) is None:
        await db.execute(delete(ResearchSession).where(ResearchSession.id == session_id))
    await db.commit()
    await manager.forget(run_id)


@router.get("/{run_id}/export", response_class=PlainTextResponse)
async def export_run(run_id: str, db: AsyncSession = Depends(get_db)):
    """Download the answer, its sources and the full trace as Markdown."""
    run = await _get(db, run_id, full=True)
    v = run.verification
    lines = [f"# {run.question}", "", run.answer or run.error or "No answer.", "", "## Sources", ""]
    for e in run.evidence:
        if e.cited:
            page = f", page {e.page_number}" if e.page_number else ""
            ref = f"`{e.source_ref}`" if e.source_type == "database" else e.source_ref
            lines.append(f"{e.citation_number}. {e.source_name}{page} ({e.source_type}): {ref}")
    lines += ["", "## Verification", "",
              f"{v.get('claims_supported', 0)} of {v.get('claims_checked', 0)} claims supported by their cited source."]
    lines += [f"- Removed: {r['text']} ({r['reason']})" for r in v.get("removed", [])]
    lines += ["", "## Research trace", ""]
    for s in await _trace(db, run_id):
        grade = f", grade {s['grade']:.2f}" if s.get("grade") is not None else ""
        lines.append(f"{s['step']}. **{s['node']}**: {s['action']} ({s['duration_ms']} ms{grade}). {s['detail']}")
    if run.usage:
        lines += ["", f"Model {run.model}, {run.usage.llm_calls} calls, "
                      f"{run.usage.input_tokens + run.usage.output_tokens:,} tokens, {run.duration_ms / 1000:.1f} s."]
    return PlainTextResponse("\n".join(lines), media_type="text/markdown",
                             headers={"Content-Disposition": f'attachment; filename="research-{run_id[:8]}.md"'})
