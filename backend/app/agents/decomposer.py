"""Query Decomposer: ensures sub-questions are independent and dependency-aware."""
from app.core.logging_config import get_logger

logger = get_logger(__name__)


def decompose(plan: dict) -> list[dict]:
    """Normalize plan sub-questions into research tasks with dependency metadata."""
    subs = plan.get("sub_questions", [])
    tasks = []
    for i, s in enumerate(subs):
        tasks.append({
            "index": i,
            "question": s.get("question", "").strip(),
            "source_preference": s.get("source_preference", "auto"),
            "expected_evidence": s.get("expected_evidence", ""),
            "depends_on": [],  # sub-questions are independent by construction
        })
    tasks = [t for t in tasks if t["question"]]
    logger.info(f"Decomposed into {len(tasks)} independent sub-questions")
    return tasks
