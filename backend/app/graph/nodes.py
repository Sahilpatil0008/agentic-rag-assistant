"""LangGraph nodes. Each returns a partial state update and records a real trace step."""
import uuid
from datetime import UTC, datetime

from langgraph.runtime import Runtime

from app.agents import planner as planning
from app.agents import sql_writer, writer
from app.agents.grader import grade, item_grade, rewrite
from app.core.errors import BudgetExceeded, ModelOutputError, ToolError, UnsafeQuery
from app.graph.state import ResearchState
from app.services.run_context import RunContext
from app.tools import database_query as dbq
from app.tools.document_search import document_search
from app.tools.web_search import web_search

Ctx = Runtime[RunContext]
LABEL = {"documents": "document search", "database": "database query", "web": "web search"}


async def classifier(state: ResearchState, runtime: Ctx) -> dict:
    ctx, question = runtime.context, state["question"]
    async with ctx.step("classifier", "Classifying the question", query=question) as step:
        preview: list[dict] = []
        if "documents" in state["catalog"]:
            preview = [{"source_name": p["source_name"], "text": planning.focus(p["text"], question)}
                       for p in await document_search(question, 2, state.get("document_ids"))]
        try:
            result = await planning.classify(ctx, question, state["catalog"], state.get("history", []), preview)
            standalone = getattr(result, "full_question", "").strip() or question
            source, reason = result.source, result.analysis
            multi = result.multi_hop or planning.needs_steps(standalone)
        except (BudgetExceeded, ModelOutputError) as exc:
            standalone, multi, source = question, False, next(iter(state["catalog"]))
            reason = f"Used direct retrieval: {exc}"
            step.update(status="warning")
        step.update(f"Question classified as {'multi-hop' if multi else 'simple'}", detail=reason)
        if not multi:
            step.update(tasks=[{"question": standalone, "source": source, "depends_on": []}])
        if standalone != question:
            step.update(detail=f"{reason} Understood as: {standalone}")
    out = {"standalone": standalone, "preview": preview, "current": 0, "route": "planner" if multi else "router",
           "plan": {"complexity": "multi-hop" if multi else "simple", "reason": reason,
                    "standalone_question": standalone}, "usage": ctx.snapshot()}
    if not multi:
        out["tasks"] = [planning.new_task(0, standalone, source)]
    return out


async def planner(state: ResearchState, runtime: Ctx) -> dict:
    ctx = runtime.context
    async with ctx.step("planner", "Planning the research", query=state["standalone"]) as step:
        try:
            subs = await planning.plan(ctx, state["standalone"], state["catalog"], state.get("preview"))
            step.update(f"Research plan with {len(subs)} step{'s' if len(subs) != 1 else ''}",
                        detail="; ".join(f"{s.source}: {s.expected_evidence}" for s in subs))
        except (BudgetExceeded, ModelOutputError) as exc:
            subs = [planning.SubQuestion(question=state["standalone"], source=next(iter(state["catalog"])))]
            step.update("Planning skipped, researching the question directly", status="warning", detail=str(exc))
    return {"plan": state["plan"] | {"proposed": [s.model_dump() for s in subs]}, "usage": ctx.snapshot()}


async def decomposer(state: ResearchState, runtime: Ctx) -> dict:
    ctx = runtime.context
    async with ctx.step("decomposer", "Preparing sub-questions") as step:
        proposed = [planning.SubQuestion(**s) for s in state["plan"]["proposed"]]
        tasks = planning.decompose(state["standalone"], proposed, ctx.limits.max_sub_questions, list(state["catalog"]))
        chained = sum(bool(t["depends_on"]) for t in tasks)
        step.update(f"{len(tasks)} sub-question{'s' if len(tasks) != 1 else ''} created",
                    tasks=[{k: t[k] for k in ("question", "source", "depends_on")} for t in tasks],
                    detail=" | ".join(t["question"] for t in tasks)
                    + (f" ({chained} using earlier answers)" if chained else ""))
    return {"tasks": tasks, "current": 0}


async def router(state: ResearchState, runtime: Ctx) -> dict:
    """Select the retrieval tool for the current task, resolving dependencies and enforcing budgets first."""
    ctx, tasks, i = runtime.context, state["tasks"], state["current"]
    if i >= len(tasks):
        return {"route": "aggregator"}
    task = tasks[i]
    if reason := ctx.stop_reason():
        async with ctx.step("budget", "Execution limit reached, research stopped") as step:
            step.update(status="warning", detail=reason)
        for t in tasks[i:]:
            if t["status"] == "pending":
                t["status"] = "skipped"
        return {"route": "aggregator", "stopped": reason, "tasks": tasks}
    async with ctx.step("router", "Selecting a tool", task=i, retry_count=task["retries"]) as step:
        if task["depends_on"] and not task["tried"]:
            failed = [d for d in task["depends_on"] if tasks[d]["status"] != "answered"]
            if failed:
                task["status"] = "skipped"
                step.update("Skipped, an earlier answer is missing", status="warning",
                            detail=f"Needs sub-question {failed[0] + 1}", query=task["question"])
                return {"route": "router", "current": i + 1, "tasks": tasks, "usage": ctx.snapshot()}
            findings = [(tasks[d]["question"], tasks[d]["finding"]) for d in task["depends_on"]]
            try:
                task["question"] = task["query"] = await planning.resolve_dependencies(ctx, task, findings)
            except (BudgetExceeded, ModelOutputError):
                task["question"] = task["query"] = planning.with_findings(task["question"], findings)
        step.update(f"Selected {LABEL[task['source']]}", source=task["source"], query=task["query"],
                    detail=task["expected_evidence"])
    return {"route": task["source"], "tasks": tasks, "usage": ctx.snapshot()}


def _collect(task: dict, items: list[dict], source: str, query: str, limit: int) -> None:
    """Merge new evidence into the task, best first, without duplicates."""
    task["tried"].append({"source": source, "query": query, "results": len(items)})
    now = datetime.now(UTC).isoformat()
    for item in items:
        item |= {"id": str(uuid.uuid4()), "task": task["index"], "retrieved_at": now}
        item["evidence_grade"] = item_grade(item, task["question"])
    # New database results replace old ones: an earlier query that failed grading would only mislead.
    kept = [e for e in task["evidence"] if source != "database" and e["source_type"] != "database"]
    seen: set[tuple] = set()
    merged = []
    for e in sorted(items + kept, key=lambda e: -e["retrieval_score"]):
        key = (e["source_ref"], e["text"][:200])
        if key not in seen:
            seen.add(key)
            merged.append(e)
    top = merged[0]["retrieval_score"] if merged else 0
    task["evidence"] = [e for e in merged if e["retrieval_score"] >= 0.3 * top][:limit]


async def document_retriever(state: ResearchState, runtime: Ctx) -> dict:
    ctx, tasks = runtime.context, state["tasks"]
    task = tasks[state["current"]]
    async with ctx.step("document_retriever", "Searching documents", task=task["index"], query=task["query"],
                        source="documents", retry_count=task["retries"]) as step:
        ctx.count_retrieval()
        items = await document_search(task["query"], ctx.limits.top_k, state.get("document_ids"))
        _collect(task, items, "documents", task["query"], ctx.limits.top_k)
        names = ", ".join(dict.fromkeys(i["source_name"] for i in items))
        step.update(f"{len(items)} passage{'s' if len(items) != 1 else ''} retrieved", evidence_count=len(items),
                    detail=f"From {names}" if names else "No matching passages")
    return {"tasks": tasks, "usage": ctx.snapshot()}


async def web_retriever(state: ResearchState, runtime: Ctx) -> dict:
    ctx, tasks = runtime.context, state["tasks"]
    task = tasks[state["current"]]
    async with ctx.step("web_retriever", "Searching the web", task=task["index"], query=task["query"],
                        source="web", retry_count=task["retries"]) as step:
        ctx.count_retrieval()
        items: list[dict] = []
        try:
            items, provider = await web_search(task["query"], ctx.limits.top_k)
            pages = len({i["source_ref"] for i in items})
            step.update(f"{len(items)} web passage{'s' if len(items) != 1 else ''} retrieved",
                        evidence_count=len(items), detail=f"{pages} page(s) via {provider}")
        except ToolError as exc:
            step.update("Web search failed", status="error", detail=str(exc), evidence_count=0)
        _collect(task, items, "web", task["query"], ctx.limits.top_k)
    return {"tasks": tasks, "usage": ctx.snapshot()}


async def database_retriever(state: ResearchState, runtime: Ctx) -> dict:
    """Write SQL, validate it, run it read-only. A failed query is repaired once within the same step budget."""
    ctx, tasks = runtime.context, state["tasks"]
    task = tasks[state["current"]]
    async with ctx.step("database_retriever", "Querying the database", task=task["index"], query=task["query"],
                        source="database", retry_count=task["retries"]) as step:
        available = await dbq.load_datasets(state.get("datasets"))
        schema = dbq.relevant_schema(task["query"], available)
        failures: list[tuple[str, str]] = list(task.get("sql_failures", []))
        items: list[dict] = []
        for _ in range(2):
            sql = ""
            try:
                sql = await sql_writer.write_sql(ctx, task["query"], schema, failures)
                ctx.count_retrieval()
                result = await dbq.run_sql(sql, available, task["question"])
            except (UnsafeQuery, ToolError, ModelOutputError) as exc:
                failures.append((sql, str(exc)))
                step.update("Query rejected", status="warning", detail=f"{exc} SQL: {sql}", evidence_count=0)
                continue
            except BudgetExceeded as exc:
                step.update("Query not run", status="warning", detail=str(exc), evidence_count=0)
                break
            if result.pop("empty"):
                failures.append((sql, "It returned no rows."))
                step.update("Query returned no rows", status="warning", detail=result["source_ref"], evidence_count=0)
            else:
                rows = result["meta"]["row_count"]
                items = [result]
                failures.append((sql, "The result did not answer the question."))
                step.update(f"{rows} row{'s' if rows != 1 else ''} returned", status="success", evidence_count=1,
                            detail=result["source_ref"])
            break
        task["sql_failures"] = failures[-2:]
        _collect(task, items, "database", task["query"], ctx.limits.top_k)
    return {"tasks": tasks, "usage": ctx.snapshot()}


async def grader(state: ResearchState, runtime: Ctx) -> dict:
    ctx, tasks, i = runtime.context, state["tasks"], state["current"]
    task = tasks[i]
    async with ctx.step("grader", "Grading evidence", task=i, query=task["question"], retry_count=task["retries"],
                        evidence_count=len(task["evidence"])) as step:
        result = await grade(ctx, task["question"], task["evidence"],
                             [tasks[d]["finding"] for d in task["depends_on"] if tasks[d]["finding"]])
        task["grade"] = result.model_dump()
        detail = result.explanation
        if result.missing_information and not result.sufficient:
            detail += f" Missing: {result.missing_information}"
        step.update(f"Evidence {'sufficient' if result.sufficient else 'insufficient'}", grade=result.evidence_score,
                    detail=detail, status="success" if result.sufficient else "warning")
    if result.sufficient:
        task["status"], task["finding"] = "answered", result.finding
    elif task["retries"] < ctx.limits.max_retries and not ctx.stop_reason():
        return {"tasks": tasks, "route": "rewriter", "usage": ctx.snapshot()}
    else:
        task["status"] = "insufficient"
    return {"tasks": tasks, "route": "router", "current": i + 1, "usage": ctx.snapshot()}


async def rewriter(state: ResearchState, runtime: Ctx) -> dict:
    ctx, tasks = runtime.context, state["tasks"]
    task = tasks[state["current"]]
    async with ctx.step("rewriter", "Rewriting the query", task=task["index"], query=task["query"]) as step:
        previous = task["source"]
        task["query"], task["source"] = await rewrite(ctx, task, state["catalog"])
        task["retries"] += 1
        switched = f", switching to {LABEL[task['source']]}" if task["source"] != previous else ""
        step.update(f"Query rewritten{switched}", detail=f"New query: {task['query']}", source=task["source"],
                    retry_count=task["retries"])
    return {"tasks": tasks, "usage": ctx.snapshot()}


async def aggregator(state: ResearchState, runtime: Ctx) -> dict:
    """Keep evidence from answered sub-questions, merge duplicates, and give each item its citation number."""
    ctx, tasks = runtime.context, state["tasks"]
    async with ctx.step("aggregator", "Combining evidence") as step:
        used: list[dict] = []
        rejected: list[dict] = []
        seen: dict[tuple, dict] = {}
        for task in tasks:
            for item in task["evidence"]:
                key = (item["source_ref"], item["text"][:200])
                if task["status"] != "answered":
                    rejected.append(item)
                elif key not in seen:
                    seen[key] = item
                    used.append(item)
        rejected = [r for r in rejected if (r["source_ref"], r["text"][:200]) not in seen]
        for number, item in enumerate(used + rejected, start=1):
            item["number"] = number
        answered = sum(t["status"] == "answered" for t in tasks)
        kinds = ", ".join(sorted({u["source_type"] for u in used})) or "none"
        step.update(f"{len(used)} evidence item{'s' if len(used) != 1 else ''} combined", evidence_count=len(used),
                    detail=f"{answered} of {len(tasks)} sub-questions answered. Source types: {kinds}.",
                    status="success" if used else "warning")
    return {"evidence": used, "rejected": rejected}


def insufficient_answer(state: ResearchState, withheld: bool = False) -> str:
    """State plainly what was searched and what is missing. Contains no claims about the topic."""
    if withheld:
        return ("I found related evidence, but the drafted answer could not be matched to it, so it was withheld. "
                "The passages are listed below. Rephrasing the question or using a larger model may help.")
    lines = ["I could not find enough evidence in the enabled sources to answer this question.", ""]
    for t in state["tasks"]:
        tried = ", ".join(dict.fromkeys(LABEL[a["source"]] for a in t["tried"])) or "nothing yet"
        missing = t["grade"].get("missing_information") or ("not researched" if not t["tried"] else "no direct answer")
        lines.append(f"- **{t['question']}** Tried {tried}. Missing: {missing.rstrip('.')}.")
    if state.get("stopped"):
        lines += ["", f"Research stopped early. {state['stopped']}."]
    hint = "Upload a document that covers this" + ("" if "web" in state["catalog"] else ", or turn on web search") + "."
    return "\n".join(lines + ["", hint])


async def generator(state: ResearchState, runtime: Ctx) -> dict:
    ctx, items = runtime.context, state["evidence"]
    async with ctx.step("generator", "Writing the answer", evidence_count=len(items)) as step:
        if not items:
            step.update("Reported insufficient evidence", status="warning",
                        detail="No sub-question reached the evidence threshold, so no answer was generated.")
            return {"answer": insufficient_answer(state), "route": "end", "status": "insufficient",
                    "verification": {"verified": False, "claims_checked": 0, "claims_supported": 0, "citations": [],
                                     "removed": [], "unknown_citations": [], "contradiction": "", "method": "none"},
                    "usage": ctx.snapshot()}

        async def on_token(token: str) -> None:
            await ctx.emit({"type": "token", "text": token})

        gaps = [t["question"] for t in state["tasks"] if t["status"] != "answered"]
        answer, generated = await writer.synthesize(ctx, state["standalone"], items, gaps, on_token)
        step.update("Answer drafted" if generated else "Answer quoted from evidence",
                    status="success" if generated else "warning",
                    detail=f"Written by {ctx.model} from {len(items)} evidence items" if generated
                    else "The model budget ran out, so the best-matching evidence is quoted verbatim.")
    return {"answer": answer, "route": "verifier", "usage": ctx.snapshot()}


async def verifier(state: ResearchState, runtime: Ctx) -> dict:
    ctx, items = runtime.context, state["evidence"]
    async with ctx.step("verifier", "Verifying claims", evidence_count=len(items)) as step:
        answer, report = await writer.verify(ctx, state["question"], state["answer"], items)
        report["sub_questions"] = len(state["tasks"])
        report["sub_questions_answered"] = sum(t["status"] == "answered" for t in state["tasks"])
        if not report["claims_supported"]:
            status, answer = "insufficient", insufficient_answer(state, withheld=True)
        else:
            answer = writer.cover_dropped_questions(answer, report, state["tasks"], items)
            complete = report["sub_questions_answered"] == report["sub_questions"] and not report["uncovered"]
            status = "completed" if complete else "partial"
        removed = len(report["removed"])
        detail = f"{report['claims_supported']} of {report['claims_checked']} claims supported ({report['method']})."
        detail += f" {removed} removed from the answer." if removed else ""
        detail += " Evidence quoted in place of a removed claim." if report.get("quoted") else ""
        detail += f" Sources disagree: {report['contradiction']}" if report["contradiction"] else ""
        clean = report["claims_supported"] and not removed and not report["contradiction"]
        step.update("Answer verified" if clean else "Answer corrected" if report["claims_supported"]
                    else "Verification failed", status="success" if clean else "warning", detail=detail)
    if state.get("stopped") and status == "partial":
        answer += f"\n\n*Research stopped early. {state['stopped']}.*"
    return {"answer": answer, "verification": report, "status": status, "usage": ctx.snapshot()}


