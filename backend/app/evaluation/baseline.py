"""Single-pass RAG baseline: embed → vector search → top-K → answer (no agents)."""
import time
from sqlalchemy.orm import Session
from app.retrieval.vector_store import hybrid_search
from app.services.llm_service import LLMService
from app.core.logging_config import get_logger

logger = get_logger(__name__)


def baseline_rag(db: Session, question: str, top_k: int = 5) -> dict:
    """One retrieval pass, one answer. Returns answer + metrics for comparison."""
    t0 = time.time()
    llm = LLMService()
    hits = hybrid_search(db, question, top_k=top_k)
    evidence = [{
        "id": f"chunk-{h['chunk_id']}",
        "source_type": "document",
        "source_name": h["filename"],
        "source_ref": h["document_id"],
        "page_number": h["page_number"],
        "text": h["text"],
        "retrieval_score": h["score"],
    } for h in hits]
    if not evidence:
        answer = "I could not find relevant information in the documents to answer this question."
    elif llm.mode == "openai":
        system = "Answer the question using only the passages. Cite with [chunk-N] markers."
        ctx = "\n".join(f"[chunk-{h['chunk_id']}] {h['text'][:500]}" for h in hits)
        try:
            answer = llm.chat(system, f"Question: {question}\n\nPassages:\n{ctx}", max_tokens=800)
        except Exception:
            answer = llm.extractive_answer(question, evidence)
    else:
        answer = llm.extractive_answer(question, evidence)
    return {
        "answer": answer,
        "evidence": evidence,
        "latency_ms": int((time.time() - t0) * 1000),
        "tokens": llm.total_tokens,
        "cost_usd": llm.cost_usd,
        "tool_calls": 1,
        "retries": 0,
        "llm_mode": llm.mode,
    }
