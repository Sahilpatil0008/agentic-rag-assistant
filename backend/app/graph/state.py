"""Typed state for the research graph. Plain JSON types only, so every step can be checkpointed."""
from typing import TypedDict


class ResearchState(TypedDict, total=False):
    question: str           # as asked
    standalone: str         # with follow-up references resolved
    history: list[dict]     # earlier messages in the session
    catalog: dict           # enabled source -> what it contains
    preview: list[dict]     # closest passages, shown to the classifier and planner
    document_ids: list[str] | None
    datasets: list[str] | None
    plan: dict
    tasks: list[dict]       # see planner.new_task
    current: int
    route: str              # chosen by the last node, read by conditional edges
    stopped: str            # reason research ended early
    evidence: list[dict]    # numbered evidence used in the answer
    rejected: list[dict]    # retrieved but not used
    answer: str
    verification: dict
    status: str
    usage: dict
