"""Evidence Grader: scores retrieved evidence and decides whether to retry.

Scores: evidence_score (overall), relevance, coverage, confidence, missing info,
retry recommendation. LLM grading when configured; deterministic lexical grading
offline. LLM scores are never treated as proof — verification happens separately.
"""
import re
from pydantic import BaseModel
from app.core.config import settings
from app.services.llm_service import LLMService
from app.core.logging_config import get_logger

logger = get_logger(__name__)


class GradeResult(BaseModel):
    evidence_score: float
    relevance_score: float
    coverage_score: float
    confidence: str  # high/medium/low
    missing_information: str
    retry_recommended: bool
    explanation: str


def _lexical_grade(sub_question: str, evidence: list[dict]) -> GradeResult:
    from app.retrieval.nlp import Vocabulary, content_tokens
    if not evidence:
        return GradeResult(evidence_score=0.0, relevance_score=0.0, coverage_score=0.0,
                           confidence="low", missing_information="No evidence retrieved",
                           retry_recommended=True, explanation="Retrieval returned nothing.")
    # NLP scoring: spell-correct the question against the evidence vocabulary
    # and stem both sides, so typos don't wrongly mark good evidence as weak.
    vocab = Vocabulary.from_texts(ev.get("text", "") for ev in evidence)
    q_tokens = set(vocab.normalize(sub_question)) or set(content_tokens(sub_question))
    best_rel, total_cov = 0.0, 0.0
    for ev in evidence:
        t_tokens = set(content_tokens(ev.get("text", "")))
        rel = len(q_tokens & t_tokens) / len(q_tokens) if q_tokens else 0.0
        best_rel = max(best_rel, rel)
        total_cov = max(total_cov, len(ev.get("text", "")) / 800.0)
    coverage = min(1.0, total_cov)
    # Irrelevant evidence can never pass on length alone: relevance is a gate.
    if best_rel < 0.15:
        score = min(0.6 * best_rel + 0.4 * coverage, 0.2)
    else:
        score = round(0.6 * best_rel + 0.4 * coverage, 4)
    conf = "high" if score >= 0.7 else ("medium" if score >= settings.evidence_threshold else "low")
    retry = score < settings.evidence_threshold
    missing = "" if not retry else "Evidence does not sufficiently cover the sub-question; try a rewritten query or another source."
    return GradeResult(evidence_score=score, relevance_score=round(best_rel, 4),
                       coverage_score=round(coverage, 4), confidence=conf,
                       missing_information=missing, retry_recommended=retry,
                       explanation=f"Lexical relevance={best_rel:.2f}, coverage={coverage:.2f}.")


def grade_evidence(llm: LLMService, sub_question: str, evidence: list[dict]) -> GradeResult:
    if llm.mode == "openai" and evidence:
        system = ("You are an evidence grader. Return ONLY JSON: evidence_score, relevance_score, "
                  "coverage_score (0-1), confidence ('high'|'medium'|'low'), missing_information, "
                  "retry_recommended (bool), explanation.")
        user = f"Sub-question: {sub_question}\nEvidence:\n" + "\n---\n".join(
            e.get("text", "")[:800] for e in evidence[:4])
        try:
            import json
            raw = llm.chat(system, user, max_tokens=500)
            data = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))
            return GradeResult(**data)
        except Exception as e:
            logger.warning(f"LLM grading failed, using lexical grader: {e}")
    return _lexical_grade(sub_question, evidence)
