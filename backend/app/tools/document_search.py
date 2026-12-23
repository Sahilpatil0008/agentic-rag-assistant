"""Document Search Tool."""
from app.database.session import SessionLocal
from app.retrieval.search import hybrid_search


async def document_search(query: str, top_k: int, document_ids: list[str] | None = None) -> list[dict]:
    """Search uploaded documents and return evidence items with filename and page."""
    async with SessionLocal() as db:
        hits = await hybrid_search(db, query, top_k, document_ids)
    return [{"source_type": "document", "source_name": h.filename, "source_ref": h.document_id,
             "page_number": h.page_number, "text": h.text, "retrieval_score": h.score,
             "meta": {"chunk_id": h.chunk_id, "similarity": round(h.similarity, 4), "ranks": h.ranks}}
            for h in hits]
