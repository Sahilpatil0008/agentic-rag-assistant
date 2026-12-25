"""Run lifecycle: background execution, live events, persistence, cancellation and resume."""
import asyncio
from contextlib import suppress
from dataclasses import dataclass, field

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from sqlalchemy import delete, func, select, update

from app.core.config import settings
from app.core.errors import AppError
from app.core.logging import get_logger
from app.database.models import (
    Document,
    Evidence,
    ResearchMessage,
    ResearchRun,
    ResearchSession,
    ResearchTask,
    ToolExecution,
    TraceStep,
    UsageMetrics,
)
from app.database.session import SessionLocal
from app.evaluation.baseline import run_baseline
from app.fast.engine import run_fast
from app.graph.workflow import RECURSION_LIMIT, build_workflow
from app.services.llm import ollama
from app.services.run_context import Limits, RunContext, Usage
from app.tools.database_query import describe, load_datasets

logger = get_logger(__name__)
ACTIVE = ("queued", "running")
RESUMABLE = ("interrupted", "failed", "cancelled")
RETRIEVERS = {"document_retriever": "document_search", "web_retriever": "web_search",
              "database_retriever": "database_query"}


@dataclass
class LiveRun:
    """In-memory view of an executing run, shared by all of its stream subscribers."""
    task: asyncio.Task | None = None
    subscribers: set[asyncio.Queue] = field(default_factory=set)
    partial: str = ""
    current: dict | None = None


async def build_catalog(options: dict) -> dict:
    """List what each enabled source contains. Sources with nothing in them are left out."""
    catalog: dict = {}
    wanted = options.get("sources", [])
    async with SessionLocal() as db:
        query = select(Document.filename).where(Document.status == "indexed").order_by(Document.created_at)
        if options.get("document_ids"):
            query = query.where(Document.id.in_(options["document_ids"]))
        names = list(await db.scalars(query))
    if "documents" in wanted and names:
        catalog["documents"] = names
    if "database" in wanted and (tables := await load_datasets(options.get("datasets"))):
        catalog["database"] = [describe(t, brief=True) for t in tables]
    if "web" in wanted:
        catalog["web"] = ["internet"]
    return catalog


class RunManager:
    def __init__(self) -> None:
        self.live: dict[str, LiveRun] = {}
        self._slots = asyncio.Semaphore(settings.max_concurrent_runs)
        self._stopping = False
        self._saver_cm = None
        self.workflow = None

    async def start(self) -> None:
        self._stopping = False
        self._saver_cm = AsyncSqliteSaver.from_conn_string(str(settings.checkpoints_path))
        self.saver = await self._saver_cm.__aenter__()
        await self.saver.setup()
        self.workflow = build_workflow(self.saver)
        async with SessionLocal() as db:
            await db.execute(update(ResearchRun).where(ResearchRun.status.in_(ACTIVE)).values(
                status="interrupted", error="The server stopped while this run was in progress."))
            await db.commit()

    async def stop(self) -> None:
        """Stop active runs. They are marked interrupted and can be resumed after a restart."""
        self._stopping = True
        tasks = [r.task for r in self.live.values() if r.task]
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self._saver_cm:
            await self._saver_cm.__aexit__(None, None, None)

    # ----- creating and controlling runs -----

    async def create(self, question: str, system: str, options: dict, session_id: str | None = None,
                     is_evaluation: bool = False) -> ResearchRun:
        async with SessionLocal() as db:
            session = await db.get(ResearchSession, session_id) if session_id else None
            if session_id and session is None:
                raise AppError("That research session no longer exists.")
            if session is None:
                session = ResearchSession(title=question[:200])
                db.add(session)
                await db.flush()
            run = ResearchRun(session_id=session.id, system=system, question=question, options=options,
                              model=options.get("model") or settings.llm_model, is_evaluation=is_evaluation)
            db.add(run)
            await db.flush()
            db.add(ResearchMessage(session_id=session.id, run_id=run.id, role="user", content=question))
            await db.commit()
            return run

    def launch(self, run_id: str, resume: bool = False) -> asyncio.Task:
        live = LiveRun()
        self.live[run_id] = live
        live.task = asyncio.create_task(self._execute(run_id, live, resume), name=f"run-{run_id}")
        return live.task

    async def cancel(self, run_id: str) -> bool:
        live = self.live.get(run_id)
        if not live or not live.task:
            return False
        live.task.cancel()
        with suppress(asyncio.CancelledError):
            await live.task
        return True

    async def resume(self, run_id: str) -> None:
        """Continue from the last checkpoint. Runs without one start over."""
        async with SessionLocal() as db:
            run = await db.get(ResearchRun, run_id)
            has_checkpoint = await self.saver.aget_tuple({"configurable": {"thread_id": run_id}}) is not None
            if not (has_checkpoint and run.system == "agentic"):
                has_checkpoint = False
                await db.execute(delete(TraceStep).where(TraceStep.run_id == run_id))
                await db.execute(delete(ToolExecution).where(ToolExecution.run_id == run_id))
            run.status, run.error = "queued", ""
            await db.commit()
        self.launch(run_id, resume=has_checkpoint)

    async def forget(self, run_id: str) -> None:
        await self.saver.adelete_thread(run_id)

    # ----- events -----

    async def _emit(self, run_id: str, live: LiveRun, event: dict) -> None:
        if event["type"] == "token":
            live.partial += event["text"]
        elif event["type"] == "step":
            if event["status"] == "running":
                live.current = event
            else:
                live.current = None
                async with SessionLocal() as db:
                    db.add(TraceStep(run_id=run_id, step=event["step"], node=event["node"], payload=event))
                    if tool := RETRIEVERS.get(event["node"]):
                        failed = event["status"] == "error"
                        db.add(ToolExecution(run_id=run_id, tool=tool, query=event["query"], status=event["status"],
                                             result_count=event["evidence_count"] or 0,
                                             duration_ms=event["duration_ms"],
                                             error=event["detail"] if failed else "",
                                             meta={"detail": event["detail"], "task": event["task"]}))
                    await db.commit()
        for queue in live.subscribers:
            queue.put_nowait(event)

    async def stream(self, run_id: str):
        """Yield every trace step, first from the database and then live, ending with a `done` event."""
        live = self.live.get(run_id)
        queue: asyncio.Queue = asyncio.Queue()
        if live:
            live.subscribers.add(queue)
        try:
            partial, current = (live.partial, live.current) if live else ("", None)
            last = 0
            async with SessionLocal() as db:
                for payload in await db.scalars(select(TraceStep.payload).where(TraceStep.run_id == run_id)
                                                .order_by(TraceStep.step)):
                    last = payload["step"]
                    yield payload
            if live:
                if current and current["step"] > last:
                    yield current
                if partial:
                    yield {"type": "token", "text": partial}
                while True:
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=15)
                    except TimeoutError:
                        yield {"type": "ping"}
                        continue
                    if event["type"] == "step" and event["step"] <= last:
                        continue
                    if event["type"] == "done":
                        break
                    yield event
            async with SessionLocal() as db:
                status = await db.scalar(select(ResearchRun.status).where(ResearchRun.id == run_id))
            yield {"type": "done", "run_id": run_id, "status": status}
        finally:
            if live:
                live.subscribers.discard(queue)

    # ----- execution -----

    async def _execute(self, run_id: str, live: LiveRun, resume: bool) -> None:
        ctx: RunContext | None = None
        try:
            async with self._slots:
                async with SessionLocal() as db:
                    run = await db.get(ResearchRun, run_id)
                    run.status = "running"
                    last_step = await db.scalar(select(func.max(TraceStep.step)).where(TraceStep.run_id == run_id))
                    history = await self._history(db, run)
                    await db.commit()
                config = {"configurable": {"thread_id": run_id}, "recursion_limit": RECURSION_LIMIT}
                saved = (await self.workflow.aget_state(config)).values if resume else {}
                ctx = RunContext(run_id, Limits(**run.options.get("limits", {})), run.model,
                                 Usage(**saved.get("usage", {})), lambda e: self._emit(run_id, live, e),
                                 (last_step or 0) + 1)
                await ollama.ensure_ready(run.model)
                if run.system == "baseline":
                    result = await run_baseline(ctx, run.question)
                else:
                    state = None if resume else {
                        "question": run.question, "history": history, "catalog": await build_catalog(run.options),
                        "document_ids": run.options.get("document_ids"), "datasets": run.options.get("datasets")}
                    if state and not state["catalog"]:
                        raise AppError("The selected sources are empty. Upload a document or turn on web search.")
                    if settings.engine == "fast":
                        result = await run_fast(ctx, state)
                    else:
                        result = await self.workflow.ainvoke(state, config, context=ctx)
                await self._save(run, result, ctx)
                if run.system == "agentic":
                    await self.forget(run_id)
        except asyncio.CancelledError:
            if self._stopping:
                await self._mark(run_id, "interrupted", "The server stopped while this run was in progress.", ctx)
            else:
                await self._mark(run_id, "cancelled", "Stopped by the user.", ctx)
        except AppError as exc:
            await self._mark(run_id, "failed", str(exc), ctx)
        except Exception:
            logger.exception("run failed", extra={"run_id": run_id})
            await self._mark(run_id, "failed", "Unexpected error. Details are in the server log.", ctx)
        finally:
            self.live.pop(run_id, None)
            for queue in live.subscribers:
                queue.put_nowait({"type": "done"})

    async def _history(self, db, run: ResearchRun) -> list[dict]:
        rows = await db.scalars(select(ResearchMessage).where(ResearchMessage.session_id == run.session_id,
                                                              ResearchMessage.run_id != run.id)
                                .order_by(ResearchMessage.id.desc()).limit(4))
        return [{"role": m.role, "content": m.content} for m in reversed(list(rows))]

    async def _mark(self, run_id: str, status: str, error: str, ctx: RunContext | None) -> None:
        async with SessionLocal() as db:
            run = await db.get(ResearchRun, run_id)
            if run:
                run.status, run.error = status, error
                if ctx:
                    run.duration_ms = ctx.elapsed_ms
                await db.commit()

    async def _save(self, run: ResearchRun, state: dict, ctx: RunContext) -> None:
        """Persist the finished run in one transaction."""
        usage = Usage(**ctx.snapshot())
        tasks = state.get("tasks", [])
        cited = set(state["verification"].get("citations", []))
        async with SessionLocal() as db:
            row = await db.get(ResearchRun, run.id)
            row.status, row.answer, row.error = state["status"], state["answer"], ""
            row.plan, row.verification = state.get("plan", {}), state["verification"]
            row.plan = row.plan | ({"stopped": state["stopped"]} if state.get("stopped") else {})
            row.tool_calls, row.duration_ms = usage.retrieval_ops, usage.elapsed_ms
            row.retries = sum(t["retries"] for t in tasks)
            db.add_all(ResearchTask(run_id=run.id, position=t["index"], question=t["question"],
                                    expected_evidence=t["expected_evidence"], source=t["source"],
                                    depends_on=t["depends_on"], status=t["status"], retry_count=t["retries"],
                                    grade=t["grade"]) for t in tasks)
            for used, items in ((True, state.get("evidence", [])), (False, state.get("rejected", []))):
                db.add_all(Evidence(id=e["id"], run_id=run.id, task_position=e["task"], citation_number=e["number"],
                                    source_type=e["source_type"], source_name=e["source_name"][:512],
                                    source_ref=e["source_ref"], page_number=e["page_number"], text=e["text"],
                                    retrieval_score=e["retrieval_score"], evidence_grade=e["evidence_grade"],
                                    cited=used and e["number"] in cited, meta=e["meta"] | {"used": used})
                           for e in items)
            await db.execute(delete(UsageMetrics).where(UsageMetrics.run_id == run.id))
            db.add(UsageMetrics(run_id=run.id, model=run.model, llm_calls=usage.llm_calls,
                                input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                                cost_usd=usage.cost_usd))
            db.add(ResearchMessage(session_id=run.session_id, run_id=run.id, role="assistant",
                                   content=state["answer"]))
            await db.commit()


manager = RunManager()
