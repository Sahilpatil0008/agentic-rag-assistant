"""Hybrid retrieval: vector similarity + NLP-enhanced BM25 with reranking.

The keyword arm is spell-tolerant: queries are spell-corrected against the
corpus vocabulary and stemmed, so "retrievel augmentd generation" still
matches "Retrieval-Augmented Generation". Works with SQLite (JSON embeddings)
locally; swap the storage layer for pgvector in Postgres deployments without
changing the search interface.
"""
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.database.models import DocumentChunk, Document
from app.services.embeddings import embed_query, cosine
from app.retrieval.nlp import Vocabulary, bm25_scores, normalize_scores, content_tokens
from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)

# Corpus index cache of plain dicts (never ORM instances — those go detached).
# Rebuilt automatically when the chunk population changes.
_INDEX: dict = {"key": None, "vocab": None, "chunks": None}


def _get_index(db: Session) -> tuple[Vocabulary, list[dict], list[list[str]]]:
    count, digest = db.query(
        func.count(DocumentChunk.id), func.coalesce(func.sum(DocumentChunk.id), 0)
    ).one()
    key = (int(count), int(digest))
    if _INDEX["key"] != key:
        rows = (
            db.query(DocumentChunk, Document.filename)
            .join(Document, DocumentChunk.document_id == Document.id)
            .all()
        )
        chunks = [{
            "chunk_id": c.id,
            "document_id": c.document_id,
            "filename": fn,
            "page_number": c.page_number,
            "text": c.text or "",
            "embedding": c.embedding or [],
        } for c, fn in rows]
        doc_tokens = [content_tokens(c["text"]) for c in chunks]
        _INDEX.update(key=key, chunks=chunks, doc_tokens=doc_tokens,
                      vocab=Vocabulary(doc_tokens))
        logger.info(f"Rebuilt retrieval index: {len(chunks)} chunks, "
                    f"{len(_INDEX['vocab'].words)} unique terms")
    return _INDEX["vocab"], _INDEX["chunks"], _INDEX["doc_tokens"]


def hybrid_search(db: Session, query: str, top_k: int | None = None,
                  document_ids: list[str] | None = None) -> list[dict]:
    """Return ranked chunks: {chunk_id, document_id, filename, page_number,
    text, score, vector_score, keyword_score} — scores in [0, 1]."""
    k = top_k or settings.max_chunks_per_source
    vocab, chunks, _ = _get_index(db)
    if not chunks:
        return []

    # NLP query pipeline: spell correction against corpus + stemming
    q_tokens = vocab.normalize(query)
    if not q_tokens:
        q_tokens = content_tokens(query)

    qvec = embed_query(query)
    kw_scores = normalize_scores(bm25_scores(q_tokens, vocab))

    scored = []
    for i, c in enumerate(chunks):
        if document_ids and c["document_id"] not in document_ids:
            continue
        vec_score = cosine(qvec, c["embedding"])
        # Hybrid fusion: semantic vector + spell-tolerant keyword ranking
        combined = 0.55 * vec_score + 0.45 * kw_scores[i]
        scored.append({
            "chunk_id": c["chunk_id"],
            "document_id": c["document_id"],
            "filename": c["filename"],
            "page_number": c["page_number"],
            "text": c["text"],
            "score": round(combined, 4),
            "vector_score": round(vec_score, 4),
            "keyword_score": round(kw_scores[i], 4),
        })
    scored.sort(key=lambda x: x["score"], reverse=True)
    # Drop near-zero matches to avoid polluting evidence
    scored = [s for s in scored if s["score"] > 0.02]
    return scored[:k]
