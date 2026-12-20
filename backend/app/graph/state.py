"""Typed LangGraph state schema for the agentic research workflow."""
from typing import TypedDict, Optional


class ResearchState(TypedDict, total=False):
    question: str
    sources: list[str]
    max_sub_questions: int
    # Planning
    plan: dict
    is_multi_hop: bool
    tasks: list[dict]
    current_task: int
    # Retrieval
    evidence: list[dict]
    task_evidence: dict  # task_idx -> list of evidence ids
    retries: dict  # task_idx -> retry count
    retrieval_ops: int
    tool_calls: int
    # Grading
    last_grade: dict
    # Budget / metrics
    input_tokens: int
    output_tokens: int
    cost_usd: float
    llm_calls: int
    start_time: float
    # Output
    answer: str
    verification: dict
    status: str  # running/completed/insufficient/failed
    trace: list[dict]
    llm_mode: str
    run_id: str
    session_id: str
