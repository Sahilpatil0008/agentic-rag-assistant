"""Research API: POST /research, GET run/trace, SSE stream, history."""
import asyncio
import json
import time
import uuid
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.database.models import ResearchRun, ResearchSession, ResearchMessage, Evidence, ToolExecution, UsageMetrics
from app.schemas.schemas import ResearchRequest, ResearchResponse
from app.graph.workflow import run_research, build_workflow, make_initial_state
from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)
router = APIRouter(prefix="/api/research", tags=["research"])


def _persist_run(db: Session, state: dict, question: str, session_id: str) -> ResearchRun:
    run = ResearchRun(
        id=state.get("run_id", str(uuid.uuid4())), session_id=session_id, question=question,
        status=state.get("status", "completed"), answer=state.get("answer", ""),
        answer_markdown=state.get("answer", ""),
        confidence=state.get("verification", {}).get("evidence_coverage", 0.0),
        coverage=state.get("verification", {}).get("evidence_coverage", 0.0),
        model=settings.openai_model if state.get("llm_mode") == "openai" else "extractive-local",
        llm_mode=state.get("llm_mode", "extractive"),
        input_tokens=state.get("input_tokens", 0), output_tokens=state.get("output_tokens", 0),
        total_tokens=state.get("input_tokens", 0) + state.get("output_tokens", 0),
        estimated_cost_usd=state.get("cost_usd", 0.0),
        tool_calls=state.get("tool_calls", 0),
        retries=sum(state.get("retries", {}).values()),
        duration_ms=int((time.time() - state.get("start_time", time.time())) * 1000),
        trace_json=state.get("trace", []), plan_json=state.get("plan", {}),
    )
    db.add(run)
    for ev in state.get("evidence", []):
        db.add(Evidence(id=ev["id"], run_id=run.id, source_type=ev["source_type"],
                        source_name=ev["source_name"], source_ref=ev["source_ref"],
                        page_number=ev.get("page_number"), text=ev["text"][:4000],
                        retrieval_score=ev.get("retrieval_score", 0.0)))
    for step in state.get("trace", []):
        if step.get("node") in ("document_retriever", "web_retriever", "database_retriever"):
            db.add(ToolExecution(run_id=run.id, tool_name=step["node"],
                                 query=step.get("detail", ""), status=step.get("status", "success"),
                                 result_count=step.get("evidence_count", 0),
                                 duration_ms=step.get("duration_ms", 0)))
    db.add(UsageMetrics(run_id=run.id, model=run.model, input_tokens=run.input_tokens,
                        output_tokens=run.output_tokens, cost_usd=run.estimated_cost_usd))
    db.commit()
    return run


@router.post("", response_model=ResearchResponse)
def post_research(req: ResearchRequest, db: Session = Depends(get_db)):
    session_id = req.session_id or str(uuid.uuid4())
    session = db.query(ResearchSession).filter(ResearchSession.id == session_id).first()
    if not session:
        session = ResearchSession(id=session_id, title=req.question[:80])
        db.add(session)
    db.add(ResearchMessage(session_id=session_id, role="user", content=req.question))
    db.commit()
    run_id = str(uuid.uuid4())
    try:
        state = run_research(req.question, req.sources, run_id, session_id, req.max_sub_questions)
    except Exception as e:
        logger.exception("Research failed")
        raise HTTPException(500, f"Research failed: {e}")
    state["run_id"] = run_id
    run = _persist_run(db, state, req.question, session_id)
    db.add(ResearchMessage(session_id=session_id, role="assistant", content=state.get("answer", "")))
    db.commit()
    citations = [{"id": e["id"], "source_type": e["source_type"], "source_name": e["source_name"],
                  "source_ref": e["source_ref"], "page_number": e.get("page_number"),
                  "snippet": e["text"][:300]} for e in state.get("evidence", [])]
    return ResearchResponse(
        run_id=run.id, session_id=session_id, status=run.status, answer=run.answer,
        answer_markdown=run.answer_markdown, confidence=run.confidence, coverage=run.coverage,
        citations=citations, trace=state.get("trace", []), plan=state.get("plan", {}),
        metrics={"tokens": run.total_tokens, "cost_usd": run.estimated_cost_usd,
                 "tool_calls": run.tool_calls, "retries": run.retries, "duration_ms": run.duration_ms},
        llm_mode=run.llm_mode,
    )


@router.get("/{run_id}")
def get_run(run_id: str, db: Session = Depends(get_db)):
    run = db.query(ResearchRun).filter(ResearchRun.id == run_id).first()
    if not run:
        raise HTTPException(404, "Run not found")
    ev = db.query(Evidence).filter(Evidence.run_id == run_id).all()
    return {"run_id": run.id, "question": run.question, "status": run.status, "answer": run.answer,
            "confidence": run.confidence, "coverage": run.coverage, "trace": run.trace_json,
            "plan": run.plan_json, "evidence": [{"id": e.id, "source_type": e.source_type,
            "source_name": e.source_name, "source_ref": e.source_ref, "page_number": e.page_number,
            "text": e.text, "retrieval_score": e.retrieval_score} for e in ev],
            "metrics": {"tokens": run.total_tokens, "cost_usd": run.estimated_cost_usd,
                        "tool_calls": run.tool_calls, "retries": run.retries, "duration_ms": run.duration_ms}}


@router.get("/{run_id}/trace")
def get_trace(run_id: str, db: Session = Depends(get_db)):
    run = db.query(ResearchRun).filter(ResearchRun.id == run_id).first()
    if not run:
        raise HTTPException(404, "Run not found")
    return {"run_id": run_id, "trace": run.trace_json, "plan": run.plan_json}


@router.post("/stream")
async def post_research_stream(req: ResearchRequest):
    """Run research and stream REAL execution events live via SSE.

    Each graph node completion emits its freshly appended trace step as soon as
    the node finishes — the frontend renders the trace while the agent works.
    """
    session_id = req.session_id or str(uuid.uuid4())
    run_id = str(uuid.uuid4())

    def gen():
        from app.database.session import SessionLocal
        from app.graph.nodes import release_llm
        workflow = build_workflow()
        initial = make_initial_state(req.question, req.sources, run_id, session_id,
                                     req.max_sub_questions)
        acc: dict = {}
        try:
            for update in workflow.stream(initial, stream_mode="updates"):
                for node_name, partial in update.items():
                    if not isinstance(partial, dict):
                        continue
                    acc.update(partial)
                    steps = partial.get("trace") or []
                    if steps:
                        event = steps[-1]
                    else:
                        event = {"step": len(acc.get("trace", [])), "node": node_name,
                                 "action": f"{node_name} running", "status": "running",
                                 "detail": ""}
                    yield f"data: {json.dumps(event)}\n\n"
            # Persist the completed run
            db = SessionLocal()
            try:
                # create session record if needed
                if not db.query(ResearchSession).filter(ResearchSession.id == session_id).first():
                    db.add(ResearchSession(id=session_id, title=req.question[:80]))
                    db.add(ResearchMessage(session_id=session_id, role="user", content=req.question))
                    db.commit()
                run = _persist_run(db, acc, req.question, session_id)
                db.add(ResearchMessage(session_id=session_id, role="assistant",
                                       content=acc.get("answer", "")))
                db.commit()
            finally:
                db.close()
            final_event = {
                "type": "done",
                "run_id": run_id,
                "status": acc.get("status", "completed"),
                "answer": acc.get("answer", ""),
                "verification": acc.get("verification", {}),
                "metrics": {"tokens": acc.get("input_tokens", 0) + acc.get("output_tokens", 0),
                            "cost_usd": acc.get("cost_usd", 0.0),
                            "tool_calls": acc.get("tool_calls", 0),
                            "retries": sum(acc.get("retries", {}).values()),
                            "duration_ms": int((time.time() - acc.get("start_time", time.time())) * 1000)},
                "evidence": [{k: e.get(k) for k in ("id", "source_type", "source_name",
                                                    "source_ref", "page_number",
                                                    "retrieval_score")}
                             for e in acc.get("evidence", [])],
                "plan": acc.get("plan", {}),
            }
            release_llm(run_id)
            yield f"data: {json.dumps(final_event)}\n\n"
        except Exception as e:
            logger.exception("Streaming research failed")
            yield f"data: {json.dumps({'type': 'error', 'detail': str(e)[:300]})}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})


@router.get("/{run_id}/stream")
async def stream_run(run_id: str, db: Session = Depends(get_db)):
    """SSE stream of the persisted trace (live events during execution are appended
    to the same trace store; this endpoint replays them as server-sent events)."""
    run = db.query(ResearchRun).filter(ResearchRun.id == run_id).first()
    if not run:
        raise HTTPException(404, "Run not found")

    async def gen():
        for step in run.trace_json or []:
            yield f"data: {json.dumps(step)}\n\n"
            await asyncio.sleep(0.05)
        yield f"data: {json.dumps({'type': 'done', 'status': run.status})}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@router.get("")
def list_runs(db: Session = Depends(get_db)):
    runs = db.query(ResearchRun).order_by(ResearchRun.created_at.desc()).limit(50).all()
    return [{"run_id": r.id, "question": r.question, "status": r.status,
             "created_at": str(r.created_at), "tokens": r.total_tokens,
             "cost_usd": r.estimated_cost_usd, "duration_ms": r.duration_ms} for r in runs]
