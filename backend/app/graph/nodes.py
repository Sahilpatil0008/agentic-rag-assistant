"""LangGraph nodes: classifier, planner, decomposer, router, retrievers, grader,
rewriter, aggregator, generator, verifier. Each node appends a real trace step."""
import time
import uuid
from app.core.config import settings
from app.core.logging_config import get_logger
from app.services.llm_service import LLMService
from app.agents.planner import plan_research
from app.agents.decomposer import decompose
from app.agents.grader import grade_evidence
from app.agents.synthesizer import synthesize, verify_answer

logger = get_logger(__name__)


def _trace(state: dict, node: str, action: str, status: str = "success",
           detail: str = "", evidence_count: int = 0, grade=None, retry_count: int = 0) -> list[dict]:
    t0 = state.get("_node_t0", time.time())
    step = {
        "step": len(state.get("trace", [])) + 1,
        "node": node,
        "action": action,
        "status": status,
        "detail": detail,
        "duration_ms": int((time.time() - t0) * 1000),
        "evidence_count": evidence_count,
        "grade": grade,
        "retry_count": retry_count,
        "timestamp": time.strftime("%H:%M:%S"),
    }
    return [step]


def _budget_exceeded(state: dict) -> bool:
    if state.get("retrieval_ops", 0) >= settings.max_retrieval_ops:
        return True
    if state.get("cost_usd", 0.0) >= settings.cost_budget_usd:
        return True
    if state.get("llm_calls", 0) >= settings.max_llm_calls:
        return True
    if time.time() - state.get("start_time", time.time()) > settings.request_timeout_s:
        return True
    return False


# One LLMService per run so token/cost counters accumulate across all nodes.
# (LangGraph does not persist in-place mutations of the state dict, so a
# registry keyed by run_id is used instead of storing the client in state.)
_LLM_REGISTRY: dict[str, LLMService] = {}


def _llm(state: dict) -> LLMService:
    key = state.get("run_id") or "default"
    llm = _LLM_REGISTRY.get(key)
    if llm is None:
        llm = LLMService()
        _LLM_REGISTRY[key] = llm
    return llm


def release_llm(run_id: str) -> None:
    """Drop the per-run LLM client after metrics have been captured."""
    _LLM_REGISTRY.pop(run_id, None)


def _sync_metrics(state: dict) -> dict:
    # One LLMService instance lives for the whole run, so state mirrors its totals
    # directly (adding them per-node would double-count).
    llm = _llm(state)
    return {
        "input_tokens": llm.input_tokens,
        "output_tokens": llm.output_tokens,
        "cost_usd": llm.cost_usd,
        "llm_calls": llm.calls,
    }


# ---------------- Nodes ----------------

def classify(state: dict) -> dict:
    state["_node_t0"] = time.time()
    plan = plan_research(_llm(state), state["question"], state.get("max_sub_questions", settings.max_sub_questions))
    is_multi = bool(plan.get("is_multi_hop"))
    trace = _trace(state, "classifier", f"Question classified as {'multi-hop' if is_multi else 'simple'}",
                   detail=plan.get("rationale", ""))
    return {"plan": plan, "is_multi_hop": is_multi, "trace": state.get("trace", []) + trace,
            **_sync_metrics(state)}


def planner(state: dict) -> dict:
    state["_node_t0"] = time.time()
    trace = _trace(state, "planner", "Research plan generated",
                   detail=f"{len(state['plan'].get('sub_questions', []))} sub-questions planned")
    return {"trace": state.get("trace", []) + trace}


def decomposer(state: dict) -> dict:
    state["_node_t0"] = time.time()
    tasks = decompose(state["plan"])
    trace = _trace(state, "decomposer", f"{len(tasks)} independent sub-questions created",
                   detail="; ".join(t["question"][:60] for t in tasks))
    return {"tasks": tasks, "current_task": 0, "retries": {}, "task_evidence": {},
            "trace": state.get("trace", []) + trace}


FILE_CUES = ("file", "document", "upload", "pdf", "docx", "spreadsheet", "excel", "csv")
DB_CUES = ("table", "database", "sql", "record", "sales", "revenue",
           "quantity", "product", "customer", "query the")
WEB_CUES = ("current", "latest", "news", "today", "2025", "2026", "recent")


def choose_source(question: str, preference: str | None, sources: list[str]) -> str:
    """Pick the retrieval tool for a sub-question.

    Priority: explicit plan preference > file/document cues (an uploaded file
    must win over generic "sales" wording) > structured-data cues > recency
    cues > default documents.
    """
    q = question.lower()
    if preference in ("documents", "web", "database") and preference in sources:
        return preference
    if any(c in q for c in FILE_CUES) and "documents" in sources:
        return "documents"
    if any(c in q for c in DB_CUES) and "database" in sources:
        return "database"
    if any(c in q for c in WEB_CUES) and "web" in sources:
        return "web"
    return "documents" if "documents" in sources else sources[0]


def router(state: dict) -> dict:
    """Decide the retrieval source for the current task."""
    state["_node_t0"] = time.time()
    idx = state.get("current_task", 0)
    task = state["tasks"][idx]
    sources = state.get("sources", ["documents", "web", "database"])
    chosen = choose_source(task["question"], task.get("source_preference"), sources)
    task["chosen_source"] = chosen
    trace = _trace(state, "router", f"Tool selected: {chosen} search",
                   detail=f"Sub-question {idx + 1}: {task['question'][:80]}")
    return {"tasks": state["tasks"], "trace": state.get("trace", []) + trace}


def _record_evidence(state: dict, items: list[dict], source: str) -> tuple[list[dict], dict]:
    idx = state.get("current_task", 0)
    ev_list = list(state.get("evidence", []))
    for it in items:
        ev = {
            "id": str(uuid.uuid4()),
            "source_type": it.get("source_type", source),
            "source_name": it.get("source_name", ""),
            "source_ref": it.get("source_ref", ""),
            "page_number": it.get("page_number"),
            "text": it.get("text", ""),
            "retrieval_score": it.get("retrieval_score", 0.0),
            "task_index": idx,
        }
        ev_list.append(ev)
    return ev_list, {"retrieval_ops": state.get("retrieval_ops", 0) + 1,
                     "tool_calls": state.get("tool_calls", 0) + 1}


def document_retriever(state: dict) -> dict:
    state["_node_t0"] = time.time()
    from app.database.session import SessionLocal
    from app.tools.document_search import document_search
    idx = state.get("current_task", 0)
    q = state["tasks"][idx]["question"]
    db = SessionLocal()
    try:
        items = document_search(db, q, top_k=settings.max_chunks_per_source)
    except Exception as e:
        logger.error(f"document_retriever failed: {e}")
        items = []
    finally:
        db.close()
    ev_list, inc = _record_evidence(state, items, "document")
    trace = _trace(state, "document_retriever", f"{len(items)} passages retrieved from documents",
                   detail=f"Query: {q[:80]}", evidence_count=len(items))
    return {"evidence": ev_list, "trace": state.get("trace", []) + trace, **inc}


def web_retriever(state: dict) -> dict:
    state["_node_t0"] = time.time()
    from app.tools.web_search import web_search
    idx = state.get("current_task", 0)
    q = state["tasks"][idx]["question"]
    try:
        items = web_search(q, max_results=5)
        status, detail = "success", f"Query: {q[:80]}"
    except Exception as e:
        items, status, detail = [], "error", str(e)[:200]
        logger.warning(f"web_retriever: {e}")
    ev_list, inc = _record_evidence(state, items, "web")
    trace = _trace(state, "web_retriever", f"{len(items)} web results retrieved", status=status,
                   detail=detail, evidence_count=len(items))
    return {"evidence": ev_list, "trace": state.get("trace", []) + trace, **inc}


def database_retriever(state: dict) -> dict:
    state["_node_t0"] = time.time()
    from app.database.session import SessionLocal
    from app.tools.database_query import run_query, describe_tables
    idx = state.get("current_task", 0)
    q = state["tasks"][idx]["question"]
    db = SessionLocal()
    items, status, detail = [], "success", ""
    try:
        tables = describe_tables(db)
        # Deterministic SQL construction from the sub-question (safe, parameterized patterns)
        ql = q.lower()
        if any(w in ql for w in ("sales", "revenue", "quantity", "sold")):
            sql = "SELECT product_name, region, quantity, revenue FROM sample_sales LIMIT 20"
        elif "customer" in ql:
            sql = "SELECT customer_name, region, segment FROM sample_customers LIMIT 20"
        elif "product" in ql or "price" in ql:
            sql = "SELECT product_name, category, price FROM sample_products LIMIT 20"
        else:
            sql = "SELECT product_name, region, quantity, revenue FROM sample_sales LIMIT 20"
        res = run_query(db, sql, description=q)
        items = [{k: res[k] for k in ("source_type", "source_name", "source_ref", "page_number", "text", "retrieval_score")}]
        detail = f"{res['row_count']} rows from {sql[:80]}"
    except Exception as e:
        status, detail = "error", str(e)[:200]
        logger.error(f"database_retriever failed: {e}")
    finally:
        db.close()
    ev_list, inc = _record_evidence(state, items, "database")
    trace = _trace(state, "database_retriever", f"{len(items)} database evidence item(s)",
                   status=status, detail=detail, evidence_count=len(items))
    return {"evidence": ev_list, "trace": state.get("trace", []) + trace, **inc}


def grader(state: dict) -> dict:
    state["_node_t0"] = time.time()
    idx = state.get("current_task", 0)
    q = state["tasks"][idx]["question"]
    ev = [e for e in state.get("evidence", []) if e.get("task_index") == idx]
    g = grade_evidence(_llm(state), q, ev)
    trace = _trace(state, "grader", f"Evidence grade: {g.evidence_score:.2f} ({g.confidence})",
                   detail=g.explanation, evidence_count=len(ev), grade=g.evidence_score,
                   retry_count=state.get("retries", {}).get(idx, 0))
    out = {"last_grade": g.model_dump(), "trace": state.get("trace", []) + trace, **_sync_metrics(state)}
    # Hard execution limits: stop further research safely, keep evidence gathered so far.
    if _budget_exceeded(state):
        out["budget_exhausted"] = True
        out["trace"] = out["trace"] + _trace(
            state, "grader", "Budget limit reached — stopping further research",
            status="warning",
            detail=(f"retrieval_ops={state.get('retrieval_ops', 0)}/{settings.max_retrieval_ops}, "
                    f"cost=${state.get('cost_usd', 0.0):.4f}/${settings.cost_budget_usd}"))
        logger.warning("Budget exhausted for run %s", state.get("run_id"))
    return out


def rewriter(state: dict) -> dict:
    state["_node_t0"] = time.time()
    idx = state.get("current_task", 0)
    task = state["tasks"][idx]
    orig = task["question"]
    # Rewrite: focus on key terms, broaden phrasing
    import re
    terms = [t for t in re.findall(r"[a-z0-9]+", orig.lower()) if len(t) > 3]
    rewritten = " ".join(terms[:8]) if terms else orig
    task["question"] = rewritten
    retries = dict(state.get("retries", {}))
    retries[idx] = retries.get(idx, 0) + 1
    trace = _trace(state, "rewriter", "Search query rewritten for retry",
                   detail=f"'{orig[:60]}' → '{rewritten[:60]}'", retry_count=retries[idx])
    return {"tasks": state["tasks"], "retries": retries, "trace": state.get("trace", []) + trace}


def aggregator(state: dict) -> dict:
    state["_node_t0"] = time.time()
    ev = state.get("evidence", [])
    trace = _trace(state, "aggregator", f"{len(ev)} evidence items combined",
                   detail=f"Sources: {sorted(set(e['source_type'] for e in ev))}", evidence_count=len(ev))
    return {"trace": state.get("trace", []) + trace}


def generator(state: dict) -> dict:
    state["_node_t0"] = time.time()
    answer = synthesize(_llm(state), state["question"], state.get("evidence", []))
    trace = _trace(state, "generator", "Final answer generated with citations",
                   detail=f"{len(state.get('evidence', []))} evidence items used")
    return {"answer": answer, "trace": state.get("trace", []) + trace, **_sync_metrics(state)}


def verifier(state: dict) -> dict:
    state["_node_t0"] = time.time()
    v = verify_answer(state.get("answer", ""), state.get("evidence", []))
    status = "completed" if v["verified"] else "insufficient"
    trace = _trace(state, "verifier", f"Answer verification: {'passed' if v['verified'] else 'failed'}",
                   status="success" if v["verified"] else "warning", detail=v["note"])
    return {"verification": v, "status": status, "trace": state.get("trace", []) + trace}
