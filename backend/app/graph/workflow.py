"""LangGraph workflow assembly: the full agentic research state machine."""
import time
from langgraph.graph import StateGraph, START, END
from app.graph.state import ResearchState
from app.graph import nodes, edges


def _advance(state: dict) -> dict:
    return {"current_task": state.get("current_task", 0) + 1}


def build_workflow():
    g = StateGraph(ResearchState)
    g.add_node("classifier", nodes.classify)
    g.add_node("planner", nodes.planner)
    g.add_node("decomposer", nodes.decomposer)
    g.add_node("router", nodes.router)
    g.add_node("document_retriever", nodes.document_retriever)
    g.add_node("web_retriever", nodes.web_retriever)
    g.add_node("database_retriever", nodes.database_retriever)
    g.add_node("grader", nodes.grader)
    g.add_node("rewriter", nodes.rewriter)
    g.add_node("next_task", _advance)
    g.add_node("aggregator", nodes.aggregator)
    g.add_node("generator", nodes.generator)
    g.add_node("verifier", nodes.verifier)

    g.add_edge(START, "classifier")
    g.add_conditional_edges("classifier", edges.after_classify, {"planner": "planner", "router": "decomposer"})
    g.add_edge("planner", "decomposer")
    g.add_edge("decomposer", "router")
    def _src_key(s: dict) -> str:
        chosen = s["tasks"][s.get("current_task", 0)].get("chosen_source", "document")
        return {"document": "document", "documents": "document",
                "web": "web", "database": "database"}.get(chosen, "document")

    g.add_conditional_edges("router", _src_key,
                            {"document": "document_retriever", "web": "web_retriever",
                             "database": "database_retriever"})
    for r in ("document_retriever", "web_retriever", "database_retriever"):
        g.add_edge(r, "grader")
    g.add_conditional_edges("grader", edges.after_grader,
                            {"rewriter": "rewriter", "next_task": "next_task", "aggregator": "aggregator"})
    g.add_conditional_edges("rewriter", edges.after_rewriter, {"router": "router"})
    g.add_edge("next_task", "router")
    g.add_edge("aggregator", "generator")
    g.add_edge("generator", "verifier")
    g.add_edge("verifier", END)
    return g.compile()


def make_initial_state(question: str, sources: list[str], run_id: str, session_id: str,
                       max_sub_questions: int | None = None) -> ResearchState:
    """Build the typed initial state for a research run."""
    from app.core.config import settings
    return {
        "question": question,
        "sources": sources or ["documents", "web", "database"],
        "max_sub_questions": max_sub_questions or settings.max_sub_questions,
        "evidence": [], "trace": [], "retries": {}, "task_evidence": {},
        "retrieval_ops": 0, "tool_calls": 0, "input_tokens": 0, "output_tokens": 0,
        "cost_usd": 0.0, "llm_calls": 0, "start_time": time.time(),
        "status": "running", "run_id": run_id, "session_id": session_id,
    }


def run_research(question: str, sources: list[str], run_id: str, session_id: str,
                 max_sub_questions: int | None = None) -> dict:
    """Execute the full workflow and return the final state."""
    workflow = build_workflow()
    initial = make_initial_state(question, sources, run_id, session_id, max_sub_questions)
    final = workflow.invoke(initial)
    from app.graph.nodes import release_llm
    release_llm(run_id)
    return final
