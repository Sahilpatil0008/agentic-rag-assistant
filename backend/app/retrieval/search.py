"""Hybrid document retrieval: dense vectors + keywords, reciprocal rank fusion, then reranking."""
import asyncio
from dataclasses import dataclass, field

import numpy as np
from sqlalchemy import Float, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.database.models import Document, DocumentChunk
from app.retrieval.nlp import Vocabulary, bm25_scores, content_tokens
from app.retrieval.reranker import reranker
from app.services.llm import ollama

RRF_K = 60


@dataclass
class Hit:
    chunk_id: int
    document_id: str
    filename: str
    page_number: int | None
    text: str
    similarity: float = 0.0
    score: float = 0.0
    ranks: dict = field(default_factory=dict)


@dataclass
class _Index:
    key: tuple
    hits: list[Hit]
    matrix: np.ndarray
    vocab: Vocabulary


class SqliteSearch:
    """Exact vector search and BM25 over an in-memory index, rebuilt when the stored chunks change."""

    def __init__(self) -> None:
        self._index: _Index | None = None
        self._lock = asyncio.Lock()

    async def _load(self, db: AsyncSession) -> _Index:
        async with self._lock:
            # Document ids are never reused, unlike SQLite row ids.
            key = tuple(await db.scalars(select(Document.id).where(Document.status == "indexed").order_by(Document.id)))
            if self._index is None or self._index.key != key:
                rows = (await db.execute(select(DocumentChunk, Document.filename).join(Document))).all()
                hits = [Hit(c.id, c.document_id, name, c.page_number, c.text) for c, name in rows]
                matrix = (np.stack([c.embedding for c, _ in rows]) if rows
                          else np.zeros((0, settings.embedding_dim), dtype=np.float32))
                vocab = await asyncio.to_thread(Vocabulary.from_texts, [f"{h.filename} {h.text}" for h in hits])
                self._index = _Index(key, hits, matrix, vocab)
            return self._index

    async def candidates(self, db, query: str, vector: np.ndarray, pool: int, document_ids: list[str] | None,
                         keyword: bool) -> tuple[list[Hit], list[Hit], list[str]]:
        index = await self._load(db)
        allowed = [i for i, h in enumerate(index.hits) if not document_ids or h.document_id in document_ids]
        if not allowed:
            return [], [], []
        sims = index.matrix @ vector
        by_vector = sorted(allowed, key=lambda i: -sims[i])[:pool]
        by_keyword: list[int] = []
        terms: list[str] = []
        if keyword:
            terms = index.vocab.normalize(query) or content_tokens(query)
            scores = await asyncio.to_thread(bm25_scores, terms, index.vocab)
            by_keyword = [i for i in sorted(allowed, key=lambda i: -scores[i])[:pool] if scores[i] > 0]

        def hit(i: int) -> Hit:
            h = index.hits[i]
            return Hit(h.chunk_id, h.document_id, h.filename, h.page_number, h.text, float(sims[i]))

        return [hit(i) for i in by_vector], [hit(i) for i in by_keyword], terms


class PostgresSearch:
    """pgvector cosine search and PostgreSQL full-text search, both index-backed."""

    async def candidates(self, db, query: str, vector: np.ndarray, pool: int, document_ids: list[str] | None,
                         keyword: bool) -> tuple[list[Hit], list[Hit], list[str]]:
        from pgvector.sqlalchemy import Vector
        from sqlalchemy import cast
        distance = cast(DocumentChunk.embedding, Vector(settings.embedding_dim)).op("<=>", return_type=Float)(
            cast(vector.tolist(), Vector(settings.embedding_dim)))
        base = select(DocumentChunk.id, DocumentChunk.document_id, Document.filename, DocumentChunk.page_number,
                      DocumentChunk.text, distance.label("distance")).join(Document)
        if document_ids:
            base = base.where(DocumentChunk.document_id.in_(document_ids))

        def hits(rows) -> list[Hit]:
            return [Hit(r.id, r.document_id, r.filename, r.page_number, r.text, 1 - float(r.distance)) for r in rows]

        by_vector = hits((await db.execute(base.order_by("distance").limit(pool))).all())
        terms = content_tokens(query)
        by_keyword: list[Hit] = []
        if keyword and terms:
            tsv = func.to_tsvector("english", DocumentChunk.text)
            tsq = func.websearch_to_tsquery("english", " or ".join(terms))
            ranked = base.where(tsv.op("@@")(tsq)).order_by(func.ts_rank_cd(tsv, tsq).desc()).limit(pool)
            by_keyword = hits((await db.execute(ranked)).all())
        return by_vector, by_keyword, terms


backend = PostgresSearch() if settings.is_postgres else SqliteSearch()


def similarity_to_relevance(similarity: float) -> float:
    """Map embedding cosine onto [0, 1]. Unrelated English text already scores near 0.5 with this model."""
    return min(1.0, max(0.0, (similarity - 0.52) / 0.30))


def term_coverage(terms: list[str], text: str) -> float:
    """Share of the query's content words that appear in the text."""
    wanted = set(terms)
    return len(wanted & set(content_tokens(text))) / len(wanted) if wanted else 0.0


async def vector_search(db: AsyncSession, query: str, top_k: int) -> list[Hit]:
    """Plain dense top-k, used by the single-pass baseline."""
    vector = (await ollama.embed([query], query=True))[0]
    hits, _, _ = await backend.candidates(db, query, vector, top_k, None, keyword=False)
    for h in hits:
        h.score = round(similarity_to_relevance(h.similarity), 4)
    return hits


async def hybrid_search(db: AsyncSession, query: str, top_k: int,
                        document_ids: list[str] | None = None) -> list[Hit]:
    """Fuse vector and keyword rankings, then rerank. `score` is relevance in [0, 1]."""
    vector = (await ollama.embed([query], query=True))[0]
    by_vector, by_keyword, terms = await backend.candidates(db, query, vector, settings.candidate_pool,
                                                            document_ids, keyword=True)
    fused: dict[int, Hit] = {}
    for name, ranking in (("vector", by_vector), ("keyword", by_keyword)):
        for rank, h in enumerate(ranking):
            fused.setdefault(h.chunk_id, h).ranks[name] = rank + 1

    def rrf(h: Hit) -> float:
        return sum(1 / (RRF_K + r) for r in h.ranks.values())

    pool = sorted(fused.values(), key=rrf, reverse=True)[:20]
    if not pool:
        return []
    scores = await reranker.score(query, [h.text for h in pool])
    for i, h in enumerate(pool):
        lexical = term_coverage(terms, f"{h.filename} {h.text}")
        blended = 0.65 * similarity_to_relevance(h.similarity) + 0.35 * lexical
        # Cross-encoders are trained on prose and under-score tables, so the blended score sets a floor.
        h.score = round(max(scores[i], 0.8 * blended) if scores else blended, 4)
    return sorted(pool, key=lambda h: h.score, reverse=True)[:top_k]
