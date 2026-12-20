"""Answer Synthesizer + Verifier: grounded answers with citations, no invented refs."""
import re
from app.services.llm_service import LLMService
from app.core.logging_config import get_logger

logger = get_logger(__name__)


def synthesize(llm: LLMService, question: str, evidence: list[dict]) -> str:
    """Generate a structured answer citing only real evidence IDs."""
    if not evidence:
        return ("## Insufficient Evidence\n\nI could not find sufficient evidence in the available "
                "sources to answer this question. No claims are made without supporting evidence.")
    if llm.mode == "openai":
        system = ("You are a research analyst. Answer ONLY from the provided evidence. "
                  "Cite every claim with the evidence ID in brackets like [a1b2c3d4]. "
                  "Never invent citations. State uncertainty explicitly.")
        ev_text = "\n".join(f"[{e['id'][:8]}] ({e['source_type']}: {e['source_name']}) {e['text'][:600]}"
                            for e in evidence)
        try:
            return llm.chat(system, f"Question: {question}\n\nEvidence:\n{ev_text}", max_tokens=1500)
        except Exception as e:
            logger.warning(f"LLM synthesis failed, using extractive: {e}")
    # Extractive synthesis: strictly evidence sentences with citation markers
    body = llm.extractive_answer(question, evidence)
    return ("## Answer\n\n" + body + "\n\n---\n*Generated in extractive mode from retrieved "
            "evidence. Configure OPENAI_API_KEY for generative synthesis.*")


def verify_answer(answer: str, evidence: list[dict]) -> dict:
    """Check that cited IDs exist in retrieved evidence; flag unsupported claims."""
    valid_ids = {e["id"][:8] for e in evidence}
    cited = set(re.findall(r"\[([0-9a-f]{8})\]", answer))
    unknown = cited - valid_ids
    supported = len(cited & valid_ids)
    coverage = supported / len(valid_ids) if valid_ids else 0.0
    ok = not unknown and supported > 0
    return {
        "verified": ok,
        "citations_found": len(cited),
        "valid_citations": supported,
        "unknown_citations": sorted(unknown),
        "evidence_coverage": round(coverage, 4),
        "note": "All citations resolve to retrieved evidence." if ok else
                "Verification failed: answer contains citations not present in retrieved evidence.",
    }
