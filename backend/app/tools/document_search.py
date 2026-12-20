"""Document Search Tool: semantic + keyword retrieval over uploaded documents."""
from sqlalchemy.orm import Session
from app.retrieval.vector_store import hybrid_search
from app.core.logging_config import get_logger

logger = get_logger(__name__)


def document_search(db: Session, query: str, top_k: int = 5) -> list[dict]:
    """Search uploaded documents. Returns evidence dicts with source attribution."""
    hits = hybrid_search(db, query, top_k=top_k)
    evidence = []
    for h in hits:
        evidence.append({
            "source_type": "document",
            "source_name": h["filename"],
            "source_ref": h["document_id"],
            "page_number": h["page_number"],
            "text": h["text"],
            "retrieval_score": h["score"],
        })
    logger.info(f"document_search: query='{query[:60]}' hits={len(evidence)}")
    return evidence
