"""Hybrid retrieval: vector similarity + keyword (BM25-style) search with reranking.

Works with SQLite (JSON embeddings) locally; swap the storage layer for pgvector
in Postgres deployments without changing the search interface.
"""
import re
from collections import Counter
from sqlalchemy.orm import Session
from app.database.models import DocumentChunk, Document
from app.services.embeddings import embed_query, cosine
from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)


def _keyword_score(query: str, text: str) -> float:
    q = Counter(re.findall(r"[a-z0-9]+", query.lower()))
    t = Counter(re.findall(r"[a-z0-9]+", text.lower()))
    if not q or not t:
        return 0.0
    hits = sum(1 for tok in q if tok in t)
    return hits / len(q)


def hybrid_search(db: Session, query: str, top_k: int | None = None,
                  document_ids: list[str] | None = None) -> list[dict]:
    """Return ranked chunks: {chunk_id, document_id, filename, page_number, text, score}."""
    k = top_k or settings.max_chunks_per_source
    q = db.query(DocumentChunk).join(Document, DocumentChunk.document_id == Document.id)
    if document_ids:
        q = q.filter(DocumentChunk.document_id.in_(document_ids))
    chunks = q.all()
    if not chunks:
        return []
    qvec = embed_query(query)
    scored = []
    for c in chunks:
        vec_score = cosine(qvec, c.embedding or [])
        kw_score = _keyword_score(query, c.text)
        # Hybrid fusion: weighted combination (reranking by combined score)
        combined = 0.6 * vec_score + 0.4 * kw_score
        scored.append({
            "chunk_id": c.id,
            "document_id": c.document_id,
            "filename": c.document.filename,
            "page_number": c.page_number,
            "text": c.text,
            "score": round(combined, 4),
            "vector_score": round(vec_score, 4),
            "keyword_score": round(kw_score, 4),
        })
    scored.sort(key=lambda x: x["score"], reverse=True)
    # Drop near-zero matches to avoid polluting evidence
    scored = [s for s in scored if s["score"] > 0.02]
    return scored[:k]
