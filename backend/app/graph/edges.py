"""Conditional routing logic for the research graph."""
from app.core.config import settings


def after_classify(state: dict) -> str:
    """Simple questions go straight to routing; multi-hop goes through planning."""
    return "planner" if state.get("is_multi_hop") else "router"


def after_grader(state: dict) -> str:
    """Retry with a rewritten query, move to next task, or finish."""
    if state.get("budget_exhausted"):
        return "aggregator"
    idx = state.get("current_task", 0)
    tasks = state.get("tasks", [])
    grade = state.get("last_grade", {})
    retries = state.get("retries", {}).get(idx, 0)
    if grade.get("retry_recommended") and retries < settings.max_retries_per_subq:
        return "rewriter"
    if idx + 1 < len(tasks):
        return "next_task"
    return "aggregator"


def after_rewriter(state: dict) -> str:
    return "router"


def after_retriever(state: dict) -> str:
    return "grader"
